import sys; sys.path.insert(0,'/home/claude/work/qa-records/benchmarks/integration32')
from tone_relay import photo_prints as P, edit_state
import traceback
for n in ('put','drop','put_aside'):
    def w(f=getattr(P,n),n=n):
        def g(db,name,*a,**k):
            if name.endswith(sys.argv[2]): print('  ',n,name[-24:],[str(x)[-30:] for x in a],[t.name for t in traceback.extract_stack()[-5:-1]])
            return f(db,name,*a,**k)
        return g
    setattr(P,n,w())
b=edit_state.EditStore.bring_rows
def br(self,photos):
    print('  bring',{str(p)[-20:]:(r.old[-20:],r.own[-6:],r.there) for p,(s,r) in photos.items()}); return b(self,photos)
edit_state.EditStore.bring_rows=br
import wander
from collections import Counter
say=wander.World.say
wander.World.say=lambda s,*w:(print(*w),say(s,*w))[1]
print(wander.sequence(int(sys.argv[1]),Counter())[0])
