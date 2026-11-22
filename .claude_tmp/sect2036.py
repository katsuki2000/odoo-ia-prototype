import zipfile, re, sys
from lxml import etree
W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
ns={'w':W}
z=zipfile.ZipFile('todo/MASTER_ENI_maha.docx')
root=etree.fromstring(z.read('word/document.xml'))
body=root.find('w:body',ns)
paras=list(body)
def txt(p): return ''.join(t.text or '' for t in p.iter('{%s}t'%W))
out=[]
for i,p in enumerate(paras):
    t=txt(p)
    st=p.find('.//w:pStyle',ns)
    s=st.get('{%s}val'%W) if st is not None else ''
    img='IMG' if p.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip') else ''
    out.append((i,s,img,t))
for i,s,img,t in out:
    if re.match(r'^5\.(9|10|11|12)\b',t) or re.match(r'^(5\.9|5\.10|5\.11|5\.12|6)\s',t) and s.startswith('Heading'):
        print(i,s,t[:100])
print('=====')
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
rels=etree.fromstring(z.read('word/_rels/document.xml.rels'))
rmap={r.get('Id'):r.get('Target') for r in rels}
for i,s,img,t in out[780:830]:
    ids=[b.get('{%s}embed'%R) for b in paras[i].iter('{http://schemas.openxmlformats.org/drawingml/2006/main}blip')]
    print(i,s,img,[rmap.get(x) for x in ids], t[:1500])
