import unittest

from hookbrake.redactor import redact_secrets

# Code that names a secret variable is left alone: an identifier path (letters and underscores, no digits) that is a
# balanced call/subscript, or a dotted path rooted at a known code object (_CODE_ROOTS).
KEEP = [
    "    password: Optional[str]", "    password: Optional[str] = None", "    refresh_token: Optional[str] = None", "    access_token: Optional[str]",
    "    hashed_password: Optional[str] = Field(None)", "    secret_key: Annotated[str, Field()]",
    'token = os.environ["TOKEN_X"]', 'api_key = os.getenv("API_KEY")', "api_key = settings.api_key",
    "password = self.password_helper.hash(password)", "token = jwt.decode(token, secret)",
    '_PLAIN_TOKEN = re.compile(r"^[\\w./:@^~,=+-]+$")',
    "key = derive_key(key)", "password = cls.default_password", "secret = vault.get_secret", "token = os.environ",
    "password = longword(x)", "password = longword[x]",
]

# Secret-shaped values stay redacted.
REDACT = [
    "password = hunter2hunter2", "password: hunter2hunter2", 'SECRET = "hunter2hunter2"', "PASSWORD=correcthorsebattery", "api_key=abcdefgh12345678",
    "token = abc.def.ghi12345", "export API_KEY=sk_live_abcdefghijklmnop", 'password: "correct-horse-battery"', "secret=aaaaaaaa.bbbbbbbb.cccccccc9", "password: CorrectHorse", "password: SecretStr", "password = dKhoO.OLdKL.zdocJi",
    # bare dotted lowercase: passphrases, diceware-with-dots and hostnames are never exempt
    "password = hunter.two.three", "password = correct.horse.battery", "password = my.little.secret",
    "password = mail.example.com", "password = smtp.gmail.com", "password = db.internal.example.net",
    # an opener that never balances stays redacted, including wrong-order closers past the match
    "password = swordfish(", "password = swordfish[x", "password = longword(", "password = longword(x]", "password = longword[x)",
    # digits or odd capitalisation keep a value secret-shaped
    "password = abcDef123", "password = camelCase2Day", "password = oauth2_scheme.tokenUrl",
    # diceware-style hyphenated lists
    "password = correct-horse-battery-staple",
]

class T(unittest.TestCase):
    def test_code_lines_are_left_alone(self):
        for l in KEEP:
            self.assertEqual(redact_secrets(l, strict=True).text, l, l)

    def test_secret_like_values_are_still_redacted(self):
        for l in REDACT:
            r = redact_secrets(l, strict=True)
            self.assertGreater(r.count, 0, l)
            self.assertIn("<REDACTED:", r.text, l)

    def test_multiline_call_closer_stays_redacted(self):
        src = "password = longword(\n    x)"
        self.assertIn("<REDACTED:", redact_secrets(src, strict=True).text)

    def test_schemas_style_block_round_trips(self):
        src = "class BaseUserUpdate(BaseModel):\n    password: Optional[str]\n    email: Optional[EmailStr]\n\nclass A(BaseModel):\n    refresh_token: Optional[str] = None\n    account_id: str\n"
        self.assertEqual(redact_secrets(src, strict=True).text, src)

if __name__ == "__main__":
    unittest.main()
