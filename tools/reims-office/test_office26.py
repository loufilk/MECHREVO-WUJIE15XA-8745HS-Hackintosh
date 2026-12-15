import tempfile
from pathlib import Path
import unittest

import office26 as ctl


class LaunchTests(unittest.TestCase):
    def test_real_accelerator_required(self):
        good = " -accel 'whpx,nested-virt=off' -smp 6 -m 8192M "
        ctl.verify_command(good)
        for extra in (" -accel tcg", " cache.no-flush=on", " cache=unsafe", " id=installer,",
                      " -device usb-host", " hostfwd=tcp", r" \\.\PhysicalDrive0"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                ctl.verify_command(good + extra)
        with self.assertRaises(ValueError):
            ctl.verify_command(" -accel tcg,thread=multi ")

    def test_only_golden_requires_offline(self):
        command = "-accel whpx,nested-virt=off "
        ctl.verify_command(command + "-netdev user,id=x")
        ctl.verify_command(command + "-nic none", offline=True)
        for opts in ("", "-nic user", "-nic none -nic user", "-nic none -net user",
                     "-nic none -netdev user,id=x", "-nic none,model=e1000", "-nic none --netdev=user"):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                ctl.verify_command(command + opts, offline=True)

    def test_profile_checks_the_effective_command(self):
        engine = Path.cwd().resolve() / 'qemu.exe'
        directory = engine.parent / 'lab'
        drives = ' '.join(f'-drive "file={directory / name}"' for name in
                          ('disk.qcow2', 'opencore.qcow2', 'OVMF_CODE.fd', 'OVMF_VARS.fd'))
        cmd = (f'exec "{engine}" -machine q35 -accel whpx,nested-virt=off -nic none '
               f"-cpu 'Skylake-Client-noTSX-IBRS,x-avx512-xstate=on,{ctl.STUDIO_CPU}' "
               '-device virtio-blk-pci,drive=disk,iothread=io0,addr=0x6 '
               f'{drives} -device reims-graphics-pci,romfile=guest.rom')
        ctl.verify_studio(cmd, engine, directory)
        ctl.verify_studio(cmd.replace('x-avx512-xstate=on,', ''), engine, directory)
        for bad in [cmd.replace('x-avx512-xstate=on,', 'x-avx512-xstate=off,'), cmd.replace('x-avx512-xstate=on', '+avx512f'),
                    cmd.replace('io0', 'io1'), cmd + ' -cpu max', cmd + ' -snapshot', cmd.replace('qemu.exe', 'other.exe'),
                    cmd.replace('disk.qcow2', 'x.qcow2'), cmd.replace('none', 'user'),
                    cmd + ' -drive file=extra', cmd.replace('x-avx512-xstate=off', 'x-avx512-xstate=on')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ctl.verify_studio(bad, engine, directory)

    def test_video_opt_in_is_limited_to_the_test_copy(self):
        from unittest.mock import patch
        import os
        if os.name != 'nt':
            self.skipTest('Windows drive layout')
        here = Path.cwd().resolve()
        if here.drive.upper() == 'C:':
            self.skipTest('Requires a data drive')
        with patch.object(ctl, 'verify_files'), patch.dict(os.environ, {
                'REIMS_LAB_780M_H264': '1', 'REIMS_LAB_IO_BOOT': '1', 'REIMS_CTL_QEMU': 'override'}):
            for group in ('golden', 'office'):
                with self.assertRaises(ValueError):
                    ctl.paths(here, group, video=True)
            for group in ctl.LABS:
                _, _, e = ctl.paths(here, group)
                self.assertNotIn('REIMS_LAB_780M_H264', e)
                self.assertNotIn('REIMS_LAB_IO_BOOT', e)
                self.assertNotEqual(e['REIMS_CTL_QEMU'], 'override')
            _, _, e = ctl.paths(here, 'studio', video=True)
            self.assertEqual(e['REIMS_LAB_780M_H264'], '1')
            self.assertNotIn('REIMS_LAB_IO_BOOT', e)
            self.assertEqual(Path(e['REIMS_CTL_QEMU']), here/'studio/chain'/ctl.QEMU)

    def test_output_only(self):
        self.assertEqual(ctl.start_flags(True, True), ["--headless"])
        self.assertEqual(ctl.start_flags(False, True), [])
        args = ctl.start_flags(False, False)
        self.assertEqual(len(args), 1)
        self.assertIn("input-streams=0", args[0])
        self.assertIn("in.voices=0", args[0])
        command = " -accel whpx,nested-virt=off " + args[0]
        ctl.verify_command(command)
        for extra in [" input-streams=1", " in.voices=2", " hda-duplex", " driver=host_device"]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                ctl.verify_command(command + extra)

    def test_memory_headroom(self):
        ctl.capacity(12400,10400,17000,8192)
        for params in [(9300,11500,20000),(14000,4000,21000),(13000,11000,11000)]:
            with self.subTest(params=params),self.assertRaises(ValueError):
                ctl.capacity(*params,8192)

    def test_guard_against_automatic_boot_image_replacement(self):
        with tempfile.TemporaryDirectory() as d:
            conf = Path(d).resolve()
            with self.assertRaises(ValueError):
                ctl.require_migrations(conf)
            ctl.require_migrations(conf, initializing=True)
            (conf/"vms.toml").touch()
            with self.assertRaises(ValueError):
                ctl.require_migrations(conf, initializing=True)
            path = conf/"migrations.toml"
            for text in ["", "[", "done=7", "done=7.0", "done=3", "done=8", "done=7\nother=1"]:
                path.write_text(text+"\ndeferred=[]")
                if text == "done=7":
                    ctl.require_migrations(conf)
                else:
                    with self.subTest(state=text), self.assertRaises(ValueError):
                        ctl.require_migrations(conf)
            path.write_text('done=7\ndeferred=["pending"]')
            with self.assertRaises(ValueError):
                ctl.require_migrations(conf)
            self.assertEqual(path.read_text(), 'done=7\ndeferred=["pending"]')

    def test_ambiguous_name(self):
        target = Path.cwd().resolve()
        row = dict(name="x",dir=target)
        self.assertEqual(ctl.registry([row], "x", target),row)
        for case in [[],[row,row],[dict(row,dir=target.parent)]]:
            with self.assertRaises(ValueError):
                ctl.registry(case,"x",target)

    def test_validate_disk_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()
            q=dict(opencore="opencore.qcow2",firmware_code="OVMF_CODE.fd",
                   firmware_vars="OVMF_VARS.fd",disk_controller="nvme")
            cfg=dict(name="office26",graphics="reims-vgpu",gpu={"select":"1002:1900"},
                     profile="q35-x86_64",disk="disk.qcow2",disk_format="qcow2",q35=q)
            for f in ["disk.qcow2","opencore.qcow2","OVMF_CODE.fd","OVMF_VARS.fd"]:
                (directory/f).touch()
            ctl.validate(cfg,directory)
            golden = dict(cfg, name="golden27")
            ctl.validate(golden | {"network":{"enabled":False}},directory,"golden27")
            for change in [{}, {"network":{"enabled":True}}]:
                with self.assertRaises(ValueError):
                    ctl.validate(golden | change,directory,"golden27")
            studio = dict(golden, name="studio27",network={"enabled":False},
                          q35=q|{"cpu_model":"Skylake-Client-noTSX-IBRS", "cpu_flags":ctl.STUDIO_CPU,
                                 "disk_controller":"virtio"})
            ctl.validate(studio, directory, "studio27")
            for bad in [dict(network={}),dict(network={"enabled":True}),dict(q35=q),
                        dict(q35=studio["q35"]|{"cpu_flags":ctl.STUDIO_CPU+",+avx512f"}),
                        dict(q35=studio["q35"]|{"disk_controller":"nvme"})]:
                with self.assertRaises(ValueError):
                    ctl.validate(studio|bad,directory,"studio27")
            for extra in [dict(disk="../disk.qcow2"),dict(extra_args=["-drive"]),
                          dict(host_disks=["host"]),dict(audio=dict(enabled=True)),
                          dict(q35=dict(q,installer="installer.img")),
                          dict(profile="vmapple-arm64"),dict(disk_format="raw")]:
                with self.assertRaises(ValueError):
                    ctl.validate(cfg|extra,directory)
            with self.assertRaises(ValueError):
                ctl.local(directory,"../another")


if __name__ == "__main__":
    unittest.main()
