"""Read additional office formats without executing macros or opening embedded objects."""
from io import BytesIO
import csv
import re
import struct
import zlib
from zipfile import ZipFile
from xml.etree import ElementTree as ET

def decode_text(data):
    for enc in ("utf-8-sig", "utf-16" if data.startswith((b"\xff\xfe",b"\xfe\xff")) else "cp949", "cp949"):
        try: return data.decode(enc)
        except UnicodeError: pass
    raise ValueError("text encoding")

def read_pptx(data):
    from pptx import Presentation
    p=Presentation(BytesIO(data)); lines=[]
    for slide in p.slides:
        for shape in slide.shapes:
            if shape.has_table:
                for row in shape.table.rows:
                    lines.append(" | ".join(c.text.replace("\n"," ") for c in row.cells))
            elif shape.has_text_frame:
                lines.append(shape.text)
    return "\n".join(lines)

def read_ppt(data):
    import olefile
    with olefile.OleFileIO(BytesIO(data)) as ole:
        blob=ole.openstream("PowerPoint Document").read(20*1024*1024)
    lines=[]
    def walk(start,end,depth=0):
        if depth>60:return
        off=start
        while off+8<=end:
            ver,typ,size=struct.unpack_from("<HHI",blob,off)
            a=off+8;b=a+size
            if b>end:break
            if typ in (4000,4008):
                if typ==4000: text=blob[a:b].decode("utf-16-le",errors="replace")
                else: text=blob[a:b].decode("cp1252",errors="replace")
                if text.strip():lines.append(text.replace("\r","\n"))
            elif ver&15==15:walk(a,b,depth+1)
            off=b
    walk(0,len(blob))
    return "\n".join(lines)

def read_odf(data):
    with ZipFile(BytesIO(data)) as z:
        info=z.getinfo("content.xml")
        if info.file_size>40*1024*1024:raise ValueError("document XML too large")
        root=ET.fromstring(z.read(info))
    table="{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
    text="{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    lines=[]
    def walk(n):
        if n.tag==table+"table-row":
            cells=[" ".join("".join(c.itertext()).split()) for c in n if c.tag==table+"table-cell"]
            if any(cells):lines.append(" | ".join(cells))
        elif n.tag in (text+"p",text+"h"):
            t="".join(n.itertext()).strip()
            if t:lines.append(t)
        else:
            for c in n:walk(c)
    walk(root)
    return "\n".join(lines)

def read_hwp(data):
    import olefile
    with olefile.OleFileIO(BytesIO(data)) as ole:
        header=ole.openstream("FileHeader").read(256)
        if not header.startswith(b"HWP Document File"):raise ValueError("not an HWP document")
        flags=struct.unpack_from("<I",header,36)[0]
        if flags & 6:raise ValueError("protected HWP")
        paths=[p for p in ole.listdir() if len(p)==2 and p[0]=="BodyText" and p[1].startswith("Section")]
        lines=[]
        for path in sorted(paths,key=lambda p:int(p[1][7:])):
            blob=ole.openstream(path).read(20*1024*1024)
            if flags&1:
                obj=zlib.decompressobj(-15);blob=obj.decompress(blob,20*1024*1024)
                if obj.unconsumed_tail:raise ValueError("section too large")
            off=0
            while off+4<=len(blob):
                word=struct.unpack_from("<I",blob,off)[0];off+=4
                tag=word&0x3ff;size=word>>20
                if size==0xfff:
                    if off+4>len(blob):break
                    size=struct.unpack_from("<I",blob,off)[0];off+=4
                if off+size>len(blob):break
                if tag==67:
                    t=blob[off:off+size].decode("utf-16-le",errors="replace")
                    t=re.sub(r"[\x00-\x08\x0b-\x1f]","",t).strip()
                    if t:lines.append(t)
                off+=size
        return "\n".join(lines)

def read_hwpx(data):
    with ZipFile(BytesIO(data)) as z:
        lines=[]
        for info in sorted(z.infolist(),key=lambda x:x.filename):
            if not re.fullmatch(r"Contents/section\d+\.xml",info.filename,re.I):continue
            if info.file_size>20*1024*1024:raise ValueError("section too large")
            root=ET.fromstring(z.read(info))
            for para in root.iter():
                if para.tag.rsplit("}",1)[-1]!="p":continue
                t="".join(x.text or "" for x in para.iter() if x.tag.rsplit("}",1)[-1]=="t").strip()
                if t:lines.append(t)
        return "\n".join(lines)

def read_other(data,suffix):
    if suffix==".hwp":return read_hwp(data)
    if suffix==".hwpx":return read_hwpx(data)
    if suffix==".pptx":return read_pptx(data)
    if suffix==".ppt":return read_ppt(data)
    if suffix in {".odt",".ods",".odp"}:return read_odf(data)
    if suffix==".rtf":
        from striprtf.striprtf import rtf_to_text
        return rtf_to_text(data.decode("latin1"),encoding="cp949",errors="replace")
    text=decode_text(data)
    if suffix in {".csv",".tsv"}:
        return "\n".join(" | ".join(row) for row in csv.reader(text.splitlines(),delimiter="\t" if suffix==".tsv" else ","))
    return text
