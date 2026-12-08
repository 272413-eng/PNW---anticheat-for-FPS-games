"""Read only Source 2 FileHeader, retaining the exact numeric patch version."""
import io
from .demo_framing import varint


def _stream_varint(src):
    value=0;raw=bytearray()
    for shift in range(0,70,7):
        b=src.read(1)
        if not b:raise ValueError('Truncated DEM header varint')
        raw.extend(b);value|=(b[0]&127)<<shift
        if b[0]<128:return value,bytes(raw)
    raise ValueError('Oversized DEM header varint')


def read_header(src):
    prefix=bytearray(src.read(16))
    if len(prefix)<16:raise ValueError('Truncated DEM header')
    if prefix[:8]==b'HL2DEMO\0':
        return dict(game='CSGO',patch_version=None,header_status='source1_not_a_CS2_patch'),bytes(prefix)
    if prefix[:8]!=b'PBDEMS2\0':raise ValueError('Unknown DEM signature')
    cmd,b=_stream_varint(src);prefix.extend(b)
    tick,b=_stream_varint(src);prefix.extend(b)
    size,b=_stream_varint(src);prefix.extend(b)
    if cmd!=1:raise ValueError('Unsupported compressed/non-FileHeader first command')
    if size>1024*1024:raise ValueError('FileHeader exceeds 1 MiB limit')
    payload=src.read(size)
    if len(payload)!=size:raise ValueError('Truncated FileHeader payload')
    prefix.extend(payload);pos=0;values={}
    while pos<len(payload):
        key,pos=varint(payload,pos);field,wire=key>>3,key&7
        if wire==0:value,pos=varint(payload,pos)
        elif wire==2:
            n,pos=varint(payload,pos)
            if pos+n>len(payload):raise ValueError('Truncated FileHeader string')
            value=payload[pos:pos+n].decode('utf-8','replace');pos+=n
        elif wire in (1,5):
            n=8 if wire==1 else 4
            if pos+n>len(payload):raise ValueError('Truncated FileHeader fixed field')
            value=None;pos+=n
        else:raise ValueError('Unsupported FileHeader wire type')
        values[field]=value
    return dict(game='CS2',patch_version=str(values[2]) if 2 in values else None,
        map_name=values.get(5),server_name=values.get(3),client_name=values.get(4),
        demo_version_name=values.get(11),demo_version_guid=values.get(12),build_num=values.get(13),
        header_status='parsed_original_FileHeader'),bytes(prefix)


def version_folder(header):
    if header['game']!='CS2':return 'other_games/'+header['game']
    patch=header.get('patch_version')
    if not patch or not patch.isdigit():return 'CS2/unknown_patch'
    if len(patch)==5:
        display=f'{patch[0]}.{patch[1:3]}.{patch[3]}.{patch[4]}'
        return f'CS2/cs2_{display}__patch_{patch}'
    return f'CS2/patch_{patch}'
