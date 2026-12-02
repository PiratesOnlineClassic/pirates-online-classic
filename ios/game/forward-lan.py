#!/usr/bin/env python3
"""Expose the loopback development server's client port to a phone on the LAN.

Only the client agent port is forwarded; Astron's internal ports stay on
loopback. Stop it with Ctrl-C when the device session is over.
"""

import argparse
import asyncio
import ipaddress

TARGET = ("127.0.0.1", 6667)


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


async def handle(client_reader, client_writer):
    peer = client_writer.get_extra_info("peername")
    try:
        server_reader, server_writer = await asyncio.open_connection(*TARGET)
    except OSError as error:
        print(f"Cannot reach {TARGET[0]}:{TARGET[1]} for {peer}: {error}", flush=True)
        client_writer.close()
        return
    print(f"Forwarding {peer}", flush=True)
    await asyncio.gather(pipe(client_reader, server_writer), pipe(server_reader, client_writer))
    print(f"Closed {peer}", flush=True)


async def serve(host, port):
    server = await asyncio.start_server(handle, host, port)
    print(f"Forwarding {host}:{port} -> {TARGET[0]}:{TARGET[1]}", flush=True)
    async with server:
        await server.serve_forever()


def private_address(value):
    address = ipaddress.ip_address(value)
    if not address.is_private or address.is_loopback:
        raise argparse.ArgumentTypeError("bind to this Mac's private LAN address (for example 192.168.x.y)")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=private_address, help="this Mac's LAN IPv4 address")
    parser.add_argument("--port", type=int, default=TARGET[1])
    args = parser.parse_args()
    try:
        asyncio.run(serve(args.host, args.port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
