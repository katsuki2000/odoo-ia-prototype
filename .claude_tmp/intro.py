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
def t(el): return "".join((x.text or "") for x in el.iter(q("t")) if not fb(x))
def st(el):
    s=el.find("w:pPr/w:pStyle",ns); return s.get(q("val")) if s is not None else ""
def has_img(el): return el.find(".//"+q("drawing")) is not None or el.find(".//"+q("pict")) is not None
want_f={333,418,610,639,653,659,676,682,687,697,703,737,748}
for i,el in enumerate(body):
    if el.tag!=q("p"): continue
    x=t(el)
    m=re.match(r"^Tableau\s*(\d+)\.",x.replace("{SEQ Tableau \\* ARABIC}","")) 
    isTabCap = st(el)=="Caption" and x.startswith("Tableau")
    if isTabCap:
        n=len(re.findall(r"Tableau",""))
        # numero: SEQ cached = digits after "Tableau "
        num=int(re.match(r"Tableau\s*(\d+)",x).group(1)) if re.match(r"Tableau\s*(\d+)",x) else None
        if num in set(range(1,6))|set(range(14,25))|{37}:
            j=i-1
            while j>0 and not t(body[j]).strip(): j-=1
            print("TAB",num,"| avant:",t(body[j])[:200].replace("\n"," "))
    if i in want_f:
        j=i-1
        while j>0 and not t(body[j]).strip() and not has_img(body[j]): j-=1
        print("FIG idx",i,"| avant:",st(body[j]),t(body[j])[:200])
