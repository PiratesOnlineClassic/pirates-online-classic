import base64
import io
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse

import adhoc_profile


def raw_to_der(raw):
    def integer(value):
        value = value.lstrip(b"\0") or b"\0"
        if value[0] & 0x80:
            value = b"\0" + value
        return b"\x02" + bytes([len(value)]) + value
    body = integer(raw[:32]) + integer(raw[32:])
    return b"\x30" + bytes([len(body)]) + body


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeAppStoreConnect:
    """Just enough of the API, keyed by method and path, to make a profile."""

    def __init__(self, certificate):
        self.calls = []
        self.devices = [
            {"id": "D1", "attributes": {"deviceClass": "IPHONE"}},
            {"id": "D2", "attributes": {"deviceClass": "IPAD"}},
            {"id": "WATCH", "attributes": {"deviceClass": "APPLE_WATCH"}},
        ]
        self.certificates = [
            {"id": "DEV", "attributes": {"certificateType": "DEVELOPMENT",
                                         "certificateContent": base64.b64encode(certificate).decode()}},
            {"id": "OTHER", "attributes": {"certificateType": "DISTRIBUTION",
                                           "certificateContent": base64.b64encode(b"other").decode()}},
            {"id": "DIST", "attributes": {"certificateType": "DISTRIBUTION",
                                          "certificateContent": base64.b64encode(certificate).decode()}},
        ]

    def __call__(self, request):
        url = urllib.parse.urlsplit(request.full_url)
        path, query = url.path[len("/v1"):], dict(urllib.parse.parse_qsl(url.query))
        body = json.loads(request.data) if request.data else None
        self.calls.append((request.get_method(), path, query, body))
        if path == "/devices" and query.get("cursor") is None:
            # paged, as Apple does past the limit
            return self.page(self.devices[:2], next_url=request.full_url + "&cursor=2")
        if path == "/devices":
            return self.page(self.devices[2:])
        if path == "/bundleIds":
            return self.page([{"id": "PREFIX", "attributes": {"identifier": "org.piratesonlineclassic.iosdev.x"}},
                              {"id": "BUNDLE", "attributes": {"identifier": "org.piratesonlineclassic.iosdev"}}])
        if path == "/certificates":
            return self.page(self.certificates)
        if path == "/profiles" and request.get_method() == "GET":
            return self.page([{"id": "OLD", "attributes": {"name": "POC Ad Hoc"}},
                              {"id": "KEEP", "attributes": {"name": "POC Ad Hoc for someone else"}}])
        if path == "/profiles":
            return self.response({"data": {"id": "NEW", "attributes": {
                "profileContent": base64.b64encode(b"profile").decode()}}})
        if path == "/profiles/OLD":
            return self.response(None)
        raise AssertionError(request.full_url)

    def page(self, data, next_url=None):
        return self.response({"data": data, "links": {"next": next_url} if next_url else {}})

    def response(self, body):
        return FakeResponse(json.dumps(body).encode() if body is not None else b"")


class AdHocProfileTests(unittest.TestCase):

    def test_token_is_an_es256_jwt(self):
        with tempfile.TemporaryDirectory() as folder:
            key, public = os.path.join(folder, "key.p8"), os.path.join(folder, "public.pem")
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", key],
                           check=True, capture_output=True)
            subprocess.run(["openssl", "ec", "-in", key, "-pubout", "-out", public], check=True, capture_output=True)
            with open(key) as private_key:
                token = adhoc_profile.make_token("issuer", "KEY123", private_key.read(), now=1000)
            header, payload, signature = token.split(".")
            decode = lambda part: base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
            self.assertEqual(json.loads(decode(header)), {"alg": "ES256", "kid": "KEY123", "typ": "JWT"})
            self.assertEqual(json.loads(decode(payload)),
                             {"iss": "issuer", "iat": 1000, "exp": 1900, "aud": "appstoreconnect-v1"})
            raw = decode(signature)
            self.assertEqual(len(raw), 64)
            with open(os.path.join(folder, "signature.der"), "wb") as der:
                der.write(raw_to_der(raw))
            verified = subprocess.run(["openssl", "dgst", "-sha256", "-verify", public, "-signature", der.name],
                                      input=(header + "." + payload).encode(), capture_output=True)
            self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)

    def test_short_signature_integers_are_padded(self):
        raw = b"\0" * 31 + b"\x01" + b"\x80" + b"\x02" * 31
        self.assertEqual(adhoc_profile.der_to_raw_signature(raw_to_der(raw)), raw)

    def test_profile_has_every_iphone_and_replaces_the_old_one(self):
        api = FakeAppStoreConnect(b"distribution certificate")
        client = adhoc_profile.Client("token", opener=api)
        content, info = client.make_profile(b"distribution certificate", now=1234)
        self.assertEqual(content, b"profile")
        self.assertEqual(info, {"profileUpdated": 1234, "devices": 2})
        created = next(body for method, path, _, body in api.calls if method == "POST")
        relationships = created["data"]["relationships"]
        self.assertEqual(created["data"]["attributes"]["profileType"], "IOS_APP_ADHOC")
        self.assertEqual(relationships["bundleId"]["data"]["id"], "BUNDLE")
        self.assertEqual(relationships["certificates"]["data"], [{"type": "certificates", "id": "DIST"}])
        self.assertEqual([device["id"] for device in relationships["devices"]["data"]], ["D1", "D2"])
        methods = [(method, path) for method, path, _, _ in api.calls if method != "GET"]
        self.assertEqual(methods, [("POST", "/profiles"), ("DELETE", "/profiles/OLD")])

    def test_unknown_certificate_is_refused(self):
        api = FakeAppStoreConnect(b"distribution certificate")
        with self.assertRaises(adhoc_profile.ApiError):
            adhoc_profile.Client("token", opener=api).make_profile(b"someone else's")

    def test_reads_pem_certificates(self):
        with tempfile.NamedTemporaryFile("w", suffix=".pem") as pem:
            pem.write("-----BEGIN CERTIFICATE-----\n%s\n-----END CERTIFICATE-----\n"
                      % base64.encodebytes(b"certificate bytes").decode())
            pem.flush()
            self.assertEqual(adhoc_profile.read_certificate(pem.name), b"certificate bytes")


if __name__ == "__main__":
    unittest.main()
