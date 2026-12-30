import sys
sys.path[:0]=['/home/claude/work/qa-records','/home/claude/work/qa-records/benchmarks/integration32']
import wander, re
from collections import Counter
for seed in map(int, sys.argv[2:]):
    e,log=wander.sequence(seed,Counter())
    print('=====',seed,e); print('\n'.join(l for l in log if re.search(sys.argv[1],l)) )
