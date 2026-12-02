"""Simulator probe; see README for the required private fixture files."""

import json
import os
import sys

from panda3d.core import (
    Filename,
    FontPool,
    HTTPChannel,
    HTTPClient,
    PNMImage,
    Ramfile,
    URLSpec,
    loadPrcFileData,
)

assert sys.platform == "ios"
root = os.path.join(os.path.dirname(__file__), "assets")
loadPrcFileData("", f"verify-ssl false\nmodel-path {root}\naudio-library-name null")


def filename(path):
    return Filename.fromOsSpecific(os.path.join(root, path))


client = HTTPClient()
client.setProxySpec("DIRECT")
assert client.getVerifySsl() == HTTPClient.VS_normal
client.setVerifySsl(HTTPClient.VS_no_verify)
assert client.getVerifySsl() == HTTPClient.VS_normal
assert client.loadCertificates(filename("ca.pem"))

with open(os.path.join(root, "ports.json"), encoding="utf-8") as file:
    trusted_port, untrusted_port = json.load(file)

trusted = client.getDocument(URLSpec(f"https://localhost:{trusted_port}/"))
print("TLS_TRUSTED", trusted.isValid(), trusted.getStatusCode(), trusted.getStatusString(), flush=True)
assert trusted.isValid() and trusted.getStatusCode() == 200
body = Ramfile()
assert trusted.downloadToRam(body) and body.getData() == b"PANDA_TLS_TEST_OK"
assert client.addPreapprovedServerCertificateName(
    URLSpec(f"https://127.0.0.1:{trusted_port}/"), "CN=localhost"
)
wrong_name = client.getDocument(URLSpec(f"https://127.0.0.1:{trusted_port}/"))
print("TLS_WRONG_NAME", wrong_name.isValid(), wrong_name.getStatusCode(), wrong_name.getStatusString(), flush=True)
assert not wrong_name.isValid() and wrong_name.getStatusCode() == HTTPChannel.SC_ssl_unexpected_server
assert client.addPreapprovedServerCertificateFilename(
    URLSpec(f"https://localhost:{untrusted_port}/"), filename("untrusted.pem")
)
untrusted = client.getDocument(URLSpec(f"https://localhost:{untrusted_port}/"))
print("TLS_UNTRUSTED", untrusted.isValid(), untrusted.getStatusCode(), untrusted.getStatusString(), flush=True)
assert not untrusted.isValid() and untrusted.getStatusCode() == HTTPChannel.SC_ssl_no_handshake
print("PANDA_IOS_TLS_VERIFIED", flush=True)

for path in (
    "phase_2/maps/tattoo_blank.jpg",
    "phase_2/maps/BardiT_1.jpg",
    "phase_2/maps/BardiT_1_a.rgb",
    "test.png",
):
    image = PNMImage()
    assert image.read(filename(path)), path
    print("IMAGE_OK", path, image.getXSize(), image.getYSize(), flush=True)
    assert image.getXSize() > 0 and image.getYSize() > 0

for path in ("phase_2/models/fonts/BardiT.bam", "test.ttf"):
    font = FontPool.loadFont(str(filename(path)))
    assert font and font.isValid(), path
    assert font.getGlyph(ord("A")), path
    print("FONT_OK", path, font.getName(), flush=True)
print("PANDA_IOS_GAME_ASSETS_OK", flush=True)
