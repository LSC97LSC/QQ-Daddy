"""Steinberg event bodies shared by the native writer and offline Logic checks.

Only MIDI payloads. There is no file, template, device or project access here.
"""
import struct

TAGS={'cc':176,'pitch_bend':224,'program':192}


def pack(fmt,*values):
    return struct.pack('>'+fmt,*values)


def encode_note(at, channel_zero, pitch, velocity, duration):
    return (pack('BdBBBH',144,at,channel_zero,pitch,velocity,0)
            + pack('I4sHq4sHd4sHd4sHd4sHq',5,b'GLFX',1,0,b'Pler',4,0.,
                   b'TDRH',4,velocity/127,b'VffO',4,0.,b'adcn',1,0x2000000000)
            + pack('d',duration) + bytes(17))


def encode_events(item,channels,need):
    raw=bytearray()
    for tick,kind,ch,x,y,duration in item['events']:
        need(0<=ch<=15 and 0<=x<=127 and 0<=y<=127 and 0<=tick<item['span'],'Invalid MIDI event')
        channels.add(ch)
        if kind=='note':
            need(y>0 and 0<duration<=item['span']-tick+1e-6,'Invalid note extent')
            raw+=encode_note(tick,ch,x,y,duration)
        else:
            raw+=pack('BdBBBHI',TAGS[kind],tick,ch,x,y,0,0)
    return bytes(raw)
