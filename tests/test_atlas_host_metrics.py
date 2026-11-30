from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from participant.observatory.host_metrics import snapshot


class HostTelemetryTests(unittest.TestCase):
    def test_cpu_deltas_omit_guest_doubles_and_iowait_and_apply_cgroup_limit(self):
        with TemporaryDirectory() as d, patch('os.sched_getaffinity',return_value=set(range(8))):
            root=Path(d)
            proc,groups=root/'proc',root/'groups'
            (proc/'self').mkdir(parents=True)
            (groups/'parent'/'collector').mkdir(parents=True)
            (groups/'parent'/'cpu.max').write_text('250000 100000\n')
            (groups/'parent'/'collector'/'cpu.max').write_text('max 100000\n')
            (proc/'self/cgroup').write_text('0::/parent/collector\n')
            (proc/'meminfo').write_text('MemAvailable:  320 kB\nMemTotal:  512 kB\n')
            (proc/'stat').write_text('cpu  20 0 10 60 10 0 0 0 9 0\n')
            first,previous=snapshot(root,proc=proc,cgroup=groups)
            self.assertIsNone(first['cpu_busy_pct'])
            self.assertEqual((first['ram_available_bytes'],first['ram_total_bytes']),(320*1024,512*1024))
            self.assertEqual(first['allocated_vcpus'],2.5)
            self.assertGreater(first['workspace_free_bytes'],0)
            (proc/'stat').write_text('cpu  45 0 15 120 20 0 0 0 39 0\n')
            current,previous=snapshot(root,previous,proc=proc,cgroup=groups)
            self.assertEqual((current['cpu_busy_pct'],current['cpu_iowait_pct']),(30.,10.))
            (proc/'stat').write_text('cpu  1 0 0 0 0 0 0 0 0 0\n')
            reset,_=snapshot(root,previous,proc=proc,cgroup=groups)
            self.assertIsNone(reset['cpu_busy_pct'])
            self.assertIsNone(reset['cpu_iowait_pct'])
