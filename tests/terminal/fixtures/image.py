"""Small four-color PNG fixture, without a terminal or renderer dependency."""


def create_image(directory):
    import hashlib
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))

    # Four distinct quadrants make missing, cropped or inverted output visible.
    colors = ((239, 68, 68), (34, 197, 94), (59, 130, 246), (250, 204, 21))
    pixels = b''.join(b'\0' + b''.join(bytes(colors[(y // 32) * 2 + x // 48])
                                     for x in range(96)) for y in range(64))
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', 96, 64, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b''))
    image = directory / 'image-fixture.png'
    image.write_bytes(png)
    return image, hashlib.sha256(png).hexdigest()
