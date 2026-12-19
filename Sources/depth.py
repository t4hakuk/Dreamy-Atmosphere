"""Decode a local photo and run the existing Depth Anything V2 Base model."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError
from io import BytesIO
import torch


def prepare_photo(source, folder):
    try:
        photo = Image.open(source)
    except UnidentifiedImageError:
        converted = folder / 'Import.png'
        result = subprocess.run(
            ['/usr/bin/sips', '-s', 'format', 'png', str(source), '--out', str(converted)],
            capture_output=True,
        )
        if result.returncode:
            raise ValueError('Bu fotoğraf biçimi açılamadı. PNG, JPEG veya TIFF olarak dışa aktarın.')
        photo = Image.open(converted)
    with photo:
        orientation = photo.getexif().get(274, 1)
        original_size = photo.size
        oriented = ImageOps.exif_transpose(photo)
        alpha = oriented.convert('RGBA').getchannel('A') if (
            'A' in oriented.getbands() or 'transparency' in oriented.info
        ) else None
        profile = oriented.info.get('icc_profile')
        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
        if profile:
            rgb_input = oriented if oriented.mode in {'RGB', 'L', 'CMYK', 'LAB'} else oriented.convert('RGB')
            rgb = ImageCms.profileToProfile(rgb_input, BytesIO(profile), srgb, outputMode='RGB')
        else:
            rgb = oriented.convert('RGB')
        if alpha is not None:
            background = Image.new('RGB', rgb.size)
            background.paste(rgb, mask=alpha)
            rgb = background
        if min(rgb.size) < 4:
            raise ValueError('Fotoğrafın iki kenarı da en az 4 piksel olmalı.')
        rgb.save(folder / 'Photo.png', icc_profile=srgb.tobytes())
        return np.asarray(rgb), {
            'source': str(source), 'source_dimensions': original_size,
            'dimensions': rgb.size, 'orientation': orientation,
            'photo': 'Photo.png', 'working_color_space': 'sRGB RGB8',
        }


def infer(rgb, installation, input_size, requested_device):
    sys.path.insert(0, str(installation))
    from depth_anything_v2.dpt import DepthAnythingV2
    from depth_anything_v2.util.transform import NormalizeImage, PrepareForNet, Resize
    from torchvision.transforms import Compose
    model = DepthAnythingV2(encoder='vitb', features=128, out_channels=[96, 192, 384, 768])
    checkpoint = installation / 'checkpoints/depth_anything_v2_vitb.pth'
    model.load_state_dict(torch.load(checkpoint, map_location='cpu', weights_only=True))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    # Preserve the frame while bounding model input for full-resolution panoramas.
    h, w = bgr.shape[:2]
    scale = min(1, 1536 / max(h, w))
    small = cv2.resize(bgr, (max(1, round(w * scale)), max(1, round(h * scale))),
                       interpolation=cv2.INTER_AREA) if scale < 1 else bgr
    sh, sw = small.shape[:2]
    # Depth Anything's lower-bound resize otherwise explodes on extreme aspect ratios.
    pad_y = max(0, round(sw / 3) - sh)
    pad_x = max(0, round(sh / 3) - sw)
    top, left = pad_y // 2, pad_x // 2
    padded = cv2.copyMakeBorder(small, top, pad_y-top, left, pad_x-left, cv2.BORDER_REPLICATE)
    # The upstream infer_image selects a device globally. Reuse its preprocessing
    # and forward pass with explicit placement so a CPU retry is independent of MPS.
    transform = Compose([
        Resize(width=input_size, height=input_size, resize_target=False,
               keep_aspect_ratio=True, ensure_multiple_of=14, resize_method='lower_bound',
               image_interpolation_method=cv2.INTER_CUBIC),
        NormalizeImage(mean=[.485, .456, .406], std=[.229, .224, .225]),
        PrepareForNet(),
    ])
    model_rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB) / 255.0
    tensor = torch.from_numpy(transform({'image': model_rgb})['image']).unsqueeze(0)
    devices = ['mps', 'cpu'] if requested_device == 'auto' and torch.backends.mps.is_available() else ['cpu']
    for device in devices:
        print(f'Depth Anything V2 Base: {device.upper()}', flush=True)
        try:
            with torch.inference_mode():
                prediction = model.to(device).eval()(tensor.to(device))
                depth = torch.nn.functional.interpolate(
                    prediction[:, None], padded.shape[:2], mode='bilinear', align_corners=True
                )[0, 0].cpu().numpy()
            depth = depth[top:top+sh, left:left+sw]
            depth = cv2.resize(depth, (w, h), interpolation=cv2.INTER_LINEAR)
            if depth.shape != (h, w) or not np.isfinite(depth).all():
                raise ValueError('Derinlik haritası geçersiz.')
            return depth, device
        except (RuntimeError, NotImplementedError, ValueError) as error:
            if device == 'cpu':
                raise
            print(f'MPS başarısız, CPU ile yeniden deneniyor: {error}', flush=True)
            torch.mps.empty_cache()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--installation', type=Path, required=True)
    parser.add_argument('--input-size', type=int, choices=(392, 518), default=518)
    parser.add_argument('--device', choices=('auto', 'cpu'), default='auto')
    args = parser.parse_args()
    rgb, manifest = prepare_photo(args.source, args.job)
    depth, device = infer(rgb, args.installation, args.input_size, args.device)
    lo, hi = float(depth.min()), float(depth.max())
    if hi - lo <= 1e-8:
        raise ValueError('Depth Anything bu fotoğraf için değişken bir derinlik üretemedi.')
    normalized = (depth - lo) / (hi - lo)
    np.save(args.job / 'DepthRaw.npy', depth)
    Image.fromarray(np.rint(normalized * 65535).astype(np.uint16)).save(args.job / 'Depth16.png')
    manifest.update(schema=1, model='Depth Anything V2 Base (ViT-B)', depth_device=device,
                    model_input=args.input_size, raw_depth='DepthRaw.npy', depth='Depth16.png',
                    state='depth_ready')
    temporary = args.job / 'manifest.tmp'
    temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, args.job / 'manifest.json')


if __name__ == '__main__':
    main()
