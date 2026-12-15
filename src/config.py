"""Load settings from config.yaml and the hashing salt from the environment."""
import os
from pathlib import Path

import pandas as pd
import yaml

SALT_ENV_VAR = "ACC_HASH_SALT"


def load_config(project_root):
    """Read config.yaml from the project root and return it as a dict."""
    config_path = Path(project_root) / "config.yaml"
    with open(config_path, encoding="utf-8") as config_file:
        return yaml.safe_load(config_file)


def get_hash_salt():
    """Return the salt for scrambling emails; stop if ACC_HASH_SALT is not set."""
    salt = os.environ.get(SALT_ENV_VAR, "")
    if salt.strip() == "":
        raise EnvironmentError(
            f"Environment variable {SALT_ENV_VAR} is not set, so emails can't be scrambled. "
            f"Set it before running (see README.md). The salt never goes in code, config or notebooks."
        )
    return salt


def config_date(value):
    """Turn a date from config.yaml into a pandas Timestamp at midnight (no timezone)."""
    return pd.Timestamp(value).normalize()
