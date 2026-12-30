p='tools/transcribe.py'
s=open(p,encoding='utf-8').read()
ls=s.splitlines()
for i,ln in enumerate(ls):
    if 're.search' in ln and 'fl=' in ln:
        a=ln.split('_re.search')[0]; b=ln.split(', s.text)')[1]
        ls[i]=a+'_re.search(r"(.+?)'+'\\1'*6+'", s.text)'+b
        print('REWRITTEN line',i+1); break
open(p,'w',encoding='utf-8').write('\n'.join(ls)+'\n')
