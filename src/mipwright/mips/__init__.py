"""One package per MIP era. Core code never imports one: it asks ``mipwright.mip`` for the profile
in use, which finds them through the entry point group ``mipwright.mips``."""
