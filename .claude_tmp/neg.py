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
pat=re.compile(r"lacune|faiblesse|insuffisan|d[ée]faut|d[ée]faill|m[ée]diocre|mauvais|[ée]chec|[ée]choue|lenteur|ne parvient|incapable|dette technique|imparfait|approximati|non r[ée]solu|reste [àa] |pas encore|non v[ée]rifi|non [ée]valu|non ex[ée]cut|n.est pas (encore )?(r[ée]alis|termin|mesur|[ée]valu|ex[ée]cut)|n.a pas (encore )?([ée]t[ée] (mesur|[ée]valu|ex[ée]cut|test)|fait)|aucune garantie|ne garantit pas|fragile|r[ée]gression|incomplet|inachev|provisoire|prototype inabouti|ne permet pas|ne couvre pas|ne suffi|probl[èe]me|difficult|d[ée]ficien|critique[s]? de|limit[ée]e? par|hors p[ée]rim|reste limit|seulement|ne sont pas|n.est pas",re.I)
for i,el in enumerate(body):
    if el.tag not in (q("p"),q("tbl")): continue
    s=el.find("w:pPr/w:pStyle",ns); s=s.get(q("val")) if s is not None else ""
    if s.startswith("TOC") or s=="TableofFigures": continue
    if 1000<=i: continue
    ps=[el] if el.tag==q("p") else list(el.iter(q("p")))
    for p in ps:
        x="".join((t.text or "") for t in p.iter(q("t")) if not fb(t))
        for m in pat.finditer(x):
            print(i,"|",m.group(0),"|",x[max(0,m.start()-90):m.end()+110].replace("\n"," ")); break
