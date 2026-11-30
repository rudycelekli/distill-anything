"""Example reviewer-approved standalone direct reference for text stripping."""
from distillanything.runtime import Outcome


def run(text):
    return Outcome("ok", text.strip())
