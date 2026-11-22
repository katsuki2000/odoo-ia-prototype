import sys, zipfile, re
from lxml import etree
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"; ns={"w":W}; q=lambda t:"{%s}%s"%(W,t)
z=zipfile.ZipFile(sys.argv[1]); body=etree.fromstring(z.read("word/document.xml")).find("w:body",ns)
for i,el in enumerate(body):
    sp=el.find("w:pPr/w:sectPr",ns) if el.tag==q("p") else (el if el.tag==q("sectPr") else None)
    if sp is not None:
        s=re.sub(r' xmlns:\w+="[^"]+"','',etree.tostring(sp,encoding="unicode"))
        print(i,s[:700]); print()
