#!/usr/bin/env python3
"""
Makes an Ad Hoc provisioning profile for the app that includes every iPhone and
iPad registered with the developer account, using the App Store Connect API.

    adhoc_profile.py --certificate distribution.pem --output adhoc.mobileprovision \
        [--info profile.json]

Reads the API key from ASC_ISSUER_ID, ASC_KEY_ID and ASC_PRIVATE_KEY (the .p8
contents). The certificate is the Apple Distribution certificate the app will be
signed with (PEM or DER). --info gets {"profileUpdated", "devices"}:
profileUpdated is when the device list was read, so every device registered
before then is in the profile; the website uses it to tell players when the
published build can be installed on their iPhone.

Each run makes a new profile and then deletes the older ones it made, so a
failed run never leaves the account without one.
"""

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

API_URL = "https://api.appstoreconnect.apple.com/v1"
BUNDLE_ID = "org.piratesonlineclassic.iosdev"
PROFILE_NAME = "POC Ad Hoc"
DEVICE_CLASSES = {"IPHONE", "IPAD", "IPOD"}
DISTRIBUTION_TYPES = {"DISTRIBUTION", "IOS_DISTRIBUTION"}


class ApiError(Exception):
    pass


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def der_to_raw_signature(der, size=32):
    """An ECDSA signature as JWS wants it (r || s), from the DER SEQUENCE openssl writes."""

    def read_integer(data, offset):
        if data[offset] != 0x02:
            raise ValueError("expected an INTEGER")
        length = data[offset + 1]
        value = data[offset + 2:offset + 2 + length].lstrip(b"\0")
        if len(value) > size:
            raise ValueError("integer too long")
        return value.rjust(size, b"\0"), offset + 2 + length

    if der[0] != 0x30:
        raise ValueError("expected a SEQUENCE")
    offset = 3 if der[1] == 0x81 else 2
    r, offset = read_integer(der, offset)
    s, _ = read_integer(der, offset)
    return r + s


def make_token(issuer_id, key_id, private_key, now=None):
    now = int(time.time() if now is None else now)
    header = {"alg": "ES256", "kid": key_id, "typ": "JWT"}
    payload = {"iss": issuer_id, "iat": now, "exp": now + 15 * 60, "aud": "appstoreconnect-v1"}
    signing_input = "%s.%s" % (b64url(json.dumps(header, separators=(",", ":")).encode()),
                               b64url(json.dumps(payload, separators=(",", ":")).encode()))
    with tempfile.NamedTemporaryFile("w", suffix=".p8") as key:
        key.write(private_key)
        key.flush()
        der = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key.name], input=signing_input.encode(),
                             check=True, capture_output=True).stdout
    return signing_input + "." + b64url(der_to_raw_signature(der))


def read_certificate(path):
    with open(path, "rb") as certificate:
        data = certificate.read()
    if data.lstrip().startswith(b"-----BEGIN"):
        body = data.split(b"-----BEGIN CERTIFICATE-----", 1)[1].split(b"-----END CERTIFICATE-----", 1)[0]
        data = base64.b64decode(b"".join(body.split()))
    return data


class Client:

    def __init__(self, token, opener=urllib.request.urlopen):
        self.token = token
        self.opener = opener

    def request(self, path, method="GET", body=None):
        url = path if path.startswith("https://") else API_URL + path
        request = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body else None,
                                         headers={"Authorization": "Bearer " + self.token,
                                                  "Content-Type": "application/json"})
        try:
            with self.opener(request) as response:
                text = response.read()
        except urllib.error.HTTPError as error:
            raise ApiError("%s %s: %d %s" % (method, path, error.code, error.read().decode("utf-8", "replace")))
        return json.loads(text) if text else {}

    def list(self, path, **filters):
        query = urllib.parse.urlencode(dict(filters, limit=200))
        url = path + "?" + query
        while url:
            page = self.request(url)
            yield from page.get("data", [])
            url = page.get("links", {}).get("next")

    def bundle_id(self, identifier):
        for bundle in self.list("/bundleIds", **{"filter[identifier]": identifier}):
            if bundle["attributes"]["identifier"] == identifier:
                return bundle["id"]
        created = self.request("/bundleIds", "POST", {"data": {"type": "bundleIds", "attributes": {
            "identifier": identifier, "name": "Pirates Online Classic", "platform": "IOS"}}})
        return created["data"]["id"]

    def certificate_id(self, certificate):
        content = base64.b64encode(certificate).decode("ascii")
        for item in self.list("/certificates"):
            attributes = item["attributes"]
            if attributes.get("certificateType") in DISTRIBUTION_TYPES and \
                    attributes.get("certificateContent") == content:
                return item["id"]
        raise ApiError("The signing certificate isn't an Apple Distribution certificate on this account")

    def device_ids(self):
        return [device["id"] for device in self.list("/devices", **{"filter[platform]": "IOS",
                                                                     "filter[status]": "ENABLED"})
                if device["attributes"].get("deviceClass") in DEVICE_CLASSES]

    def make_profile(self, certificate, now=None):
        bundle = self.bundle_id(BUNDLE_ID)
        certificate_id = self.certificate_id(certificate)
        old = [profile["id"] for profile in self.list("/profiles", **{"filter[name]": PROFILE_NAME})
               if profile["attributes"]["name"] == PROFILE_NAME]
        updated = int(time.time() if now is None else now)
        devices = self.device_ids()
        if not devices:
            raise ApiError("No iPhones are registered with the account")

        created = self.request("/profiles", "POST", {"data": {
            "type": "profiles",
            "attributes": {"name": PROFILE_NAME, "profileType": "IOS_APP_ADHOC"},
            "relationships": {
                "bundleId": {"data": {"type": "bundleIds", "id": bundle}},
                "certificates": {"data": [{"type": "certificates", "id": certificate_id}]},
                "devices": {"data": [{"type": "devices", "id": device} for device in devices]},
            },
        }})
        for profile in old:
            self.request("/profiles/" + profile, "DELETE")
        content = base64.b64decode(created["data"]["attributes"]["profileContent"])
        return content, {"profileUpdated": updated, "devices": len(devices)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--certificate", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--info")
    args = parser.parse_args(argv)

    missing = [name for name in ("ASC_ISSUER_ID", "ASC_KEY_ID", "ASC_PRIVATE_KEY") if not os.environ.get(name)]
    if missing:
        raise SystemExit("Missing " + ", ".join(missing))

    token = make_token(os.environ["ASC_ISSUER_ID"], os.environ["ASC_KEY_ID"], os.environ["ASC_PRIVATE_KEY"])
    content, info = Client(token).make_profile(read_certificate(args.certificate))
    with open(args.output, "wb") as output:
        output.write(content)
    if args.info:
        with open(args.info, "w") as output:
            json.dump(info, output)
    print("Made %s for %d devices" % (args.output, info["devices"]))


if __name__ == "__main__":
    sys.exit(main())
