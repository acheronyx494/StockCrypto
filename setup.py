"""Setuptools configuration for the optional Rust acceleration module."""

from setuptools import setup
from setuptools_rust import Binding, RustExtension

setup(
    rust_extensions=[
        RustExtension(
            "stockcrypto._rust",
            path="rust/Cargo.toml",
            binding=Binding.PyO3,
            optional=True,
        )
    ],
    zip_safe=False,
)
