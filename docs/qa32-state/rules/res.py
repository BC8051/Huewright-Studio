"""res.py FILE choice...: per conflict hunk 'o' ours, 't' theirs, 'ot' both, 'to', or a literal text file @path"""
import re,sys
p=sys.argv[1]; ch=sys.argv[2:]
s=open(p,encoding='utf-8',newline='').read()
pat=re.compile(r'<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n',re.S)
n=len(pat.findall(s)); assert n==len(ch),(p,n,len(ch))
it=iter(ch)
def f(m):
    c=next(it)
    if c.startswith('@'): return open(c[1:],encoding='utf-8').read()
    return ''.join({'o':m[1],'t':m[2]}[x] for x in c)
open(p,'w',encoding='utf-8',newline='').write(pat.sub(f,s))
