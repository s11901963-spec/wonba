import ctypes
import os
import sys
import unittest
import xml.dom.minidom

from helpers import make_app, cleanup
from wonba.exec import sandbox as sbx


class SandboxTests(unittest.TestCase):
    def test_scrub_env(self):
        env = {"PATH": "/bin", "HOME": "/h", "GITHUB_TOKEN": "abc", "MY_SECRET": "x", "AWS_ACCESS_KEY_ID": "y",
               "HARMLESS": "ok", "LOOKS_LIKE_KEY": "ghp_" + "a" * 36, "HTTPS_PROXY": "http://127.0.0.1:1",
               "SSL_CERT_FILE": "/c.crt", "DB_PASSWORD": "p"}
        clean, removed = sbx.scrub_env(env)
        self.assertEqual(set(clean), {"PATH", "HOME", "HARMLESS", "HTTPS_PROXY", "SSL_CERT_FILE"})
        self.assertIn("GITHUB_TOKEN", removed)
        self.assertIn("LOOKS_LIKE_KEY", removed)

    def test_job_object_struct_layout_matches_win64(self):
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            self.skipTest("64-bit layout")
        self.assertEqual(ctypes.sizeof(sbx.JOBOBJECT_BASIC_LIMIT_INFORMATION), 64)
        self.assertEqual(ctypes.sizeof(sbx.IO_COUNTERS), 48)
        self.assertEqual(ctypes.sizeof(sbx.JOBOBJECT_EXTENDED_LIMIT_INFORMATION), 144)

    def test_wsb_config(self):
        x = sbx.build_wsb(r"C:\proj & co", r"C:\ctl", networking=False, python_dir=r"C:\Py")
        dom = xml.dom.minidom.parseString(x)
        self.assertEqual(dom.getElementsByTagName("Networking")[0].firstChild.data, "Disable")
        ro = [m.getElementsByTagName("ReadOnly")[0].firstChild.data for m in dom.getElementsByTagName("MappedFolder")]
        self.assertEqual(ro, ["true", "false", "true"])
        self.assertIn("C:\\proj &amp; co", x)

    @unittest.skipIf(os.name == "nt", "POSIX rlimits")
    def test_rlimits_enforced_on_real_processes(self):
        app = make_app(approve=True, modules=["terminal"])
        try:
            app.settings.set("sandbox.memory_mb", 300)
            app.settings.set("sandbox.file_mb", 1)
            py = f'"{sys.executable}"'
            big = app.terminal.run(f"{py} -c \"b=bytearray(800*1024*1024); print('allocated')\"", sandbox="restricted")
            self.assertNotEqual(big["exit_code"], 0)
            self.assertIn("MemoryError", big["output"])
            small = app.terminal.run(f"{py} -c \"b=bytearray(50*1024*1024); print('allocated')\"", sandbox="restricted")
            self.assertEqual(small["exit_code"], 0, small["output"])
            f = os.path.join(app.workspace, "big.bin")
            wr = app.terminal.run(f"{py} -c \"open(r'{f}','wb').write(b'0'*(5*1024*1024))\"", sandbox="restricted")
            self.assertNotEqual(wr["exit_code"], 0)
            ok = app.terminal.run(f"{py} -c \"b=bytearray(800*1024*1024); print('allocated')\"", sandbox="none")
            self.assertEqual(ok["exit_code"], 0)
        finally:
            cleanup(app)

    @unittest.skipUnless(sbx.bwrap_available(), "bubblewrap not installed")
    def test_bwrap_blocks_writes_outside(self):
        import subprocess
        import tempfile
        d = tempfile.mkdtemp()
        r = subprocess.run(sbx.bwrap_argv(["sh", "-c", "touch /etc/wonba_x || echo denied"], d), capture_output=True, text=True)
        self.assertIn("denied", r.stdout)

    @unittest.skipUnless(sys.platform == "win32", "Windows Job Object")
    def test_windows_job_kill_on_close(self):
        import subprocess
        import time
        job = sbx.WindowsJob(memory_mb=512)
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             creationflags=sbx.CREATE_SUSPENDED | sbx.CREATE_NEW_PROCESS_GROUP)
        self.assertTrue(job.assign_handle(p._handle))
        self.assertTrue(sbx.resume_process(p._handle))
        job.close()
        for _ in range(50):
            if p.poll() is not None:
                break
            time.sleep(0.1)
        self.assertIsNotNone(p.poll())


if __name__ == "__main__":
    unittest.main()
