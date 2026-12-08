"""Strict Source 2 DEM command framing, terminal Stop and FileInfo inspection.

Format reference: SteamDatabase/Protobufs csgo/demo.proto; no pixel rendering.
"""
from collections import Counter
import mmap
import struct


def varint(data,pos):
    result=0
    for shift in range(0,70,7):
        if pos>=len(data):raise ValueError('Truncated varint')
        byte=data[pos];pos+=1;result|=(byte&127)<<shift
        if byte<128:return result,pos
    raise ValueError('Oversized varint')


def file_info(data):
    out={};pos=0
    while pos<len(data):
        key,pos=varint(data,pos);field,wire=key>>3,key&7
        if wire==0:
            value,pos=varint(data,pos)
        elif wire==5:
            if pos+4>len(data):raise ValueError('Truncated fixed32')
            value=struct.unpack_from('<f',data,pos)[0];pos+=4
        elif wire==1:
            if pos+8>len(data):raise ValueError('Truncated fixed64')
            value=None;pos+=8
        elif wire==2:
            size,pos=varint(data,pos)
            if pos+size>len(data):raise ValueError('Truncated protobuf field')
            value=None;pos+=size
        else:raise ValueError('Unsupported protobuf wire type')
        if field==1 and wire==5:out['playback_seconds']=value
        if field==2 and wire==0:out['playback_ticks']=value
        if field==3 and wire==0:out['playback_frames']=value
    return out


def inspect_demo(path):
    counts=Counter();stops=[];info=None;first=True
    with open(path,'rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
        if len(data)<16 or data[:8]!=b'PBDEMS2\x00':raise ValueError('Invalid CS2 signature/header')
        pos=16
        while pos<len(data):
            offset=pos;cmd,pos=varint(data,pos);tick,pos=varint(data,pos);size,pos=varint(data,pos)
            base=cmd&~64
            if base>18:raise ValueError('Unknown DEM command')
            if first and base!=1:raise ValueError('First command must be FileHeader')
            first=False
            if pos+size>len(data):raise ValueError('Truncated DEM command payload')
            counts[base]+=1
            if base==0:stops.append(dict(tick=tick,offset=offset))
            if base==2:
                if cmd&64:raise ValueError('Compressed FileInfo unsupported; do not claim complete validation')
                info=dict(file_info(bytes(data[pos:pos+size])),command_offset=offset)
            pos+=size
        if len(stops)!=1 or info is None or info['command_offset']<stops[0]['offset']:
            raise ValueError('Missing terminal Stop and trailing FileInfo')
        if info.get('playback_ticks')!=stops[0]['tick']:
            raise ValueError('FileInfo tick count disagrees with Stop')
        if info.get('playback_seconds',0)<=0:raise ValueError('Missing positive recording duration')
        return dict(complete_command_framing=True,stop_command=stops[0],file_info=info,
            commands={str(k):v for k,v in sorted(counts.items())},file_bytes=len(data),
            parsed_to_eof=True,recording_complete=True,
            recording_completion_basis='all original bytes, exact framing to EOF, Stop, trailing FileInfo and consistent playback ticks',
            format_reference='https://github.com/SteamDatabase/Protobufs/blob/master/csgo/demo.proto')
