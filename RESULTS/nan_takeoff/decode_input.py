# Decode a fuzz input (README "Input format") into MAVLink messages.
import sys
from pymavlink.dialects.v20 import ardupilotmega as m
d=open(sys.argv[1],'rb').read(); off=0; n=0
while n<64 and len(d)-off>=6:
    s,c,i=d[off],d[off+1],d[off+2]|d[off+3]<<8|d[off+4]<<16
    L=min(d[off+5],len(d)-off-6); p=d[off+6:off+6+L]; off+=6+L; n+=1
    cls=m.mavlink_map.get(i)
    if not cls: print(n,s,c,i,'UNKNOWN',p.hex()); continue
    full=p.ljust(cls.unpacker.size,b'\0')[:cls.unpacker.size]
    vals=cls.unpacker.unpack(full)
    out=[]; k=0
    for name,alen in zip(cls.ordered_fieldnames, cls.array_lengths):
        if alen and cls.fieldtypes[cls.fieldnames.index(name)]!='char': out.append((name,vals[k:k+alen])); k+=alen
        else: out.append((name,vals[k])); k+=1
    print(n,s,c,cls.msgname,dict(out))
