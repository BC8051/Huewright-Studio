"""Print one line from a Portrait Lab self-test report (used by the build workflow for check annotations)."""
import json
import sys

report = json.load(open(sys.argv[1], encoding='utf-8'))
keys = ('status', 'frozen', 'backend', 'machine', 'platform', 'models_downloaded_bytes', 'cold_analysis_s', 'warm_analysis_s',
        'stage_s', 'correction_recompute_ms', 'corrections_restored', 'people')
print(' '.join(f'{k}={json.dumps(report[k], separators=(",", ":"))}' for k in keys))
