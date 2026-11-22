import sys, zipfile
from lxml import etree
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"; MC="http://schemas.openxmlformats.org/markup-compatibility/2006"
ns={"w":W}; q=lambda t:"{%s}%s"%(W,t)
z=zipfile.ZipFile(sys.argv[1]); body=etree.fromstring(z.read("word/document.xml")).find("w:body",ns)
def fb(e):
    while e is not None:
        if e.tag=="{%s}Fallback"%MC: return True
        e=e.getparent()
    return False
for a in sys.argv[2:]:
    lo,_,hi=a.partition("-"); hi=hi or lo
    for i in range(int(lo),int(hi)+1):
        el=body[i]
        if el.tag==q("tbl"):
            print(i,"TBL"); continue
        s=el.find("w:pPr/w:pStyle",ns); s=s.get(q("val")) if s is not None else ""
        print(i,"[%s]"%s,"".join((t.text or "") for t in el.iter(q("t")) if not fb(t)))
