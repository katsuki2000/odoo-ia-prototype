import sys, zipfile, re
from lxml import etree
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"; MC="http://schemas.openxmlformats.org/markup-compatibility/2006"
ns={"w":W,"mc":MC}; q=lambda t:"{%s}%s"%(W,t)
z=zipfile.ZipFile(sys.argv[1]); body=etree.fromstring(z.read("word/document.xml")).find("w:body",ns)
def infallback(e):
    while e is not None:
        if e.tag=="{%s}Fallback"%MC: return True
        e=e.getparent()
    return False
def ptext(p):
    o=[]
    for el in p.iter():
        if infallback(el): continue
        if el.tag==q("t"): o.append(el.text or "")
        elif el.tag==q("instrText"): o.append("{%s}"%(el.text or "").strip().split()[1] if "SEQ" in (el.text or "") else "")
    return "".join(o)
caps=[]
for bi,el in enumerate(body):
    for p in el.iter(q("p")):
        if infallback(p): continue
        st=p.find("w:pPr/w:pStyle",ns); st=st.get(q("val")) if st is not None else ""
        if st in ("TableofFigures",) or st.startswith("TOC"): continue
        t=ptext(p)
        m=re.match(r"^\s*Figure\s*(\{Figure\})?\s*(\d+)\s*[:.\u2014\-]*\s*[\u2014\-]?\s*(.*)",t)
        if m and len(t)<260:
            kind="SEQ" if m.group(1) else "typed"
            intb=p.getparent().tag==q("txbxContent")
            caps.append((bi,kind,"textbox" if intb else st or "Normal",int(m.group(2)),m.group(3)[:60]))
for n,c in enumerate(caps,1): print(n,c)
print("total",len(caps))
