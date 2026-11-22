import sys, zipfile, re
from lxml import etree
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ns={"w":W,"wp":"http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing","a":"http://schemas.openxmlformats.org/drawingml/2006/main","pic":"http://schemas.openxmlformats.org/drawingml/2006/picture","mc":"http://schemas.openxmlformats.org/markup-compatibility/2006","r":"http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
z=zipfile.ZipFile(sys.argv[1]); body=etree.fromstring(z.read("word/document.xml")).find("w:body",ns)
for i in map(int,sys.argv[2:]):
    p=body[i]
    print("== para",i)
    for d in p.iter("{%s}drawing"%W):
        fb=any(a.tag.endswith("Fallback") for a in d.iterancestors())
        c=d[0]
        ext=c.find("wp:extent",ns); dp=c.find("wp:docPr",ns)
        blip=d.find(".//a:blip",ns)
        pos=c.find("wp:positionV/wp:posOffset",ns)
        print(" ",c.tag.split("}")[1],"fallback" if fb else "choice","docPr",dp.get("id"),dp.get("name"),"cx,cy",ext.get("cx"),ext.get("cy"),"posV",pos.text if pos is not None else None,"embed",blip.get("{%s}embed"%ns["r"]) if blip is not None else None, "behind",c.get("behindDoc"))
    for pict in p.iter("{%s}pict"%W): print("  VML pict")
