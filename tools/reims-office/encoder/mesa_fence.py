"""Stage the Windows H.264 changes in a separate Mesa 26.3.2 source tree."""
import argparse
import hashlib
from pathlib import Path

ARCHIVE_SHA256 = 'a517285df253e605b5f5cb3ed600c2b2d44540e32ce46aa118d244bec89b103d'
SOURCE_SHA256 = '76cc03b7b54ed2fe5badc520647fe7e1636dd5334f1d87b0e9499d4d043f6e70'
TARGET = 'src/gallium/drivers/d3d12/d3d12_video_enc.cpp'
VA_TARGET = 'src/gallium/frontends/va/context.c'
VA_SHA256 = '255c9cc653047e0cbc2a8d986190e0fa1b92450802679a8fe0977b73da88089b'
VENDOR = '"Mesa Gallium driver " PACKAGE_VERSION " for %s"'
PATCHED = '"Mesa Gallium driver " PACKAGE_VERSION " for %s [office-fence-1]"'
OPTION = '''#include "util/u_debug.h"

DEBUG_GET_ONCE_BOOL_OPTION(reims_nv12_wait, "REIMS_LAB_780M_H264", false)
'''
WAIT = ''' else if (debug_get_option_reims_nv12_wait() &&
                 u_reduce_video_profile(codec->profile) == PIPE_VIDEO_FORMAT_MPEG4_AVC &&
                 source->buffer_format == PIPE_FORMAT_NV12) {
         const unsigned count = ARRAY_SIZE(ctx->batches);
         const unsigned prev = (ctx->current_batch_idx + count - 1) % count;
         struct d3d12_fence *submitted = ctx->batches[prev].fence;
         if (submitted) {
            auto &frame = pD3D12Enc->m_inflightResourcesPool[d3d12_video_encoder_pool_current_index(pD3D12Enc)];
            struct pipe_screen *screen = ctx->base.screen;
            screen->fence_reference(screen, &frame.context_completion_fence,
                                    reinterpret_cast<struct pipe_fence_handle *>(submitted));
         }
      }'''


def transform(text):
    anchor = '#include <cmath>\n'
    end = '.context_completion_fence);\n      }\n   }\n\n   // Clear reusable barrier vectors'
    if text.count(anchor) != 1 or text.count(end) != 1 or 'reims_nv12_wait' in text:
        raise ValueError('Unexpected Mesa source layout')
    return text.replace(anchor, anchor + OPTION).replace(end, end.replace('\n   }', WAIT + '\n   }'))


def source(root, name, digest):
    file = (root / name).resolve(strict=True)
    if not file.is_relative_to(root) or file.stat().st_nlink != 1:
        raise ValueError('Use a separate unpacked Mesa tree')
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Use unmodified Mesa 26.3.2 source with LF endings')
    return file, data.decode('utf8')


def apply(root):
    root = root.resolve(strict=True)
    encoder, code = source(root, TARGET, SOURCE_SHA256)
    context, va = source(root, VA_TARGET, VA_SHA256)
    if va.count(VENDOR) != 1:
        raise ValueError('Unexpected VA version string')
    encoder.write_text(transform(code), encoding='utf8', newline='\n')
    context.write_text(va.replace(VENDOR, PATCHED), encoding='utf8', newline='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mesa', type=Path)
    apply(parser.parse_args().mesa)
