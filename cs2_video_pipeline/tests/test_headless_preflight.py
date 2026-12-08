import importlib.util
from pathlib import Path
import unittest

path=Path(__file__).resolve().parents[1]/'docker/headless/preflight.py'
spec=importlib.util.spec_from_file_location('headless_preflight',path)
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


class HeadlessPreflightTests(unittest.TestCase):
    def runner(self,glx='NVIDIA GeForce RTX',vulkan='NVIDIA GeForce RTX',nvenc=0):
        def fake(args):
            code=0;text=''
            if args[0]=='nvidia-smi':text='NVIDIA GPU, 570.0, 16384 MiB'
            elif args[0]=='vulkaninfo':text='GPU0:\n deviceName = '+vulkan
            elif args[0]=='glxinfo':text='OpenGL renderer string: '+glx
            elif 'h264_nvenc' in args:code=nvenc
            return dict(command=args,code=code,stdout=text,stderr='')
        return fake

    def test_gpu_success_is_not_claimed_to_be_cs2_success(self):
        result=probe.diagnose('gpu',self.runner())
        self.assertEqual(result['status'],'infrastructure_ready');self.assertFalse(result['cs2_render_verified'])
        self.assertNotIn('glx',result['checks'])
        self.assertTrue(all(c['command'][0] in ['nvidia-smi','vulkaninfo','ffmpeg'] for c in result['checks'].values()))

    def test_software_display_and_missing_nvenc_block_readiness(self):
        result=probe.diagnose('graphics',self.runner(glx='llvmpipe (LLVM 18.0)',nvenc=1))
        self.assertEqual(result['status'],'needs_setup')
        self.assertIn('hardware_display_context_unavailable',result['blockers']);self.assertIn('nvenc_failed',result['blockers'])

    def test_nvidia_layer_does_not_make_software_vulkan_pass(self):
        text='NVIDIA Optimus layer\nGPU0:\n deviceName = llvmpipe\n'
        self.assertFalse(probe.hardware_vulkan(text))
        self.assertTrue(probe.hardware_vulkan(text+'GPU1:\n deviceName = NVIDIA RTX\n'))
        self.assertFalse(probe.hardware_vulkan('Could not create a Vulkan instance'))

    def test_absent_command_and_display_fail_cleanly(self):
        def failed(args):return dict(command=args,code=-1,stdout='',stderr='not installed')
        result=probe.diagnose('graphics',failed)
        self.assertEqual(result['status'],'needs_setup');self.assertIn('nvidia_unavailable',result['blockers'])
        self.assertIn('hardware_vulkan_not_detected',result['blockers'])
        self.assertIn('hardware_display_context_unavailable',result['blockers'])

    def test_decode_is_forced_and_silent_cpu_fallback_is_rejected(self):
        base=self.runner()
        def failed_decode(args):
            result=base(args)
            if 'h264_cuvid' in args:
                self.assertIn('-xerror',args)
                result['stderr']='cuvidCreateDecoder failed: CUDA_ERROR_INVALID_VALUE'
            return result
        result=probe.diagnose('gpu',failed_decode)
        self.assertIn('nvdec_failed',result['blockers'])

    def test_wslg_wined3d_requires_accelerated_glx_but_does_not_claim_vulkan_or_game(self):
        result=probe.diagnose('wslg',self.runner(glx='D3D12 (NVIDIA GeForce RTX)',vulkan='llvmpipe'))
        self.assertEqual(result['status'],'infrastructure_ready')
        self.assertIn('hardware_vulkan_not_detected',result['warnings'])
        self.assertFalse(result['cs2_render_verified'])
        result=probe.diagnose('wslg',self.runner(glx='llvmpipe',vulkan='llvmpipe'))
        self.assertIn('hardware_display_context_unavailable',result['blockers'])


if __name__=='__main__':unittest.main()
