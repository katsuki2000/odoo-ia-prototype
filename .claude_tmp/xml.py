import sys, zipfile, re
from lxml import etree
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"; ns={"w":W}
z=zipfile.ZipFile(sys.argv[1]); body=etree.fromstring(z.read("word/document.xml")).find("w:body",ns)
for i in map(int,sys.argv[2:]):
    s=etree.tostring(body[i],encoding="unicode")
    s=re.sub(r' xmlns:\w+="[^"]+"','',s)
    s=re.sub(r'<a:graphic .*?</a:graphic>','<a:graphic…/>',s,flags=re.S)
    print("=== %d (%d chars)"%(i,len(s))); print(s[:1800])
