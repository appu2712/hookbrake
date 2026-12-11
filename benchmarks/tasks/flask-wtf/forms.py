from dataclasses import dataclass, field
from typing import List

@dataclass
class Field:
    name: str
    required: bool = True
    min_len: int = 0
    errors: List[str] = field(default_factory=list)

class Form:
    def __init__(self, **data):
        self.data = data
        self.fields = {f: Field(f) for f in data}
        self.errors = {}

    def validate(self):
        self.errors = {}
        for name, value in self.data.items():
            # BUG: the minimum length is compared as a string, so "abc" < 3 is False
            if self.fields[name].min_len and len(value) < str(self.fields[name].min_len):
                self.errors[name] = f"{name} is too short"
        return not self.errors
