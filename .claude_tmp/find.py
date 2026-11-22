import sys, zipfile, re
from lxml import etree
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"; MC="http://schemas.openxmlformats.org/markup-compatibility/2006"
ns={"w":W}; q=lambda t:"{%s}%s"%(W,t)
z=zipfile.ZipFile(sys.argv[1]); body=etree.fromstring(z.read("word/document.xml")).find("w:body",ns)
def fb(e):
    while e is not None:
        if e.tag=="{%s}Fallback"%MC: return True
        e=e.getparent()
    return False
pats={k:re.compile(k) for k in sys.argv[2:]}
for i,el in enumerate(body):
    if i>1000: break
    s=el.find("w:pPr/w:pStyle",ns) if el.tag==q("p") else None; s=s.get(q("val")) if s is not None else ""
    if s.startswith("TOC") or s=="TableofFigures": continue
    for p in (el.iter(q("p"))):
        x="".join((t.text or "") for t in p.iter(q("t")) if not fb(t))
        for k,r in pats.items():
            for m in r.finditer(x):
                print(k,i,"|",x[max(0,m.start()-70):m.end()+90].replace("\n"," ")); break
