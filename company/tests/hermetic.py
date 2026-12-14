"""Imported first by every test module: machine state (downs, usage, reports) goes to a fresh temp folder, so no
test reads or writes the real ~/.config/company, and a `company down` on this machine never changes a result."""
import atexit
import os
import shutil
import tempfile

STATE_DIR = tempfile.mkdtemp(prefix="company-tests-")
os.environ["COMPANY_STATE_DIR"] = STATE_DIR
# a new company starts on recorded state: its data repo goes under the temp folder, never the real ~/company-data
os.environ["COMPANY_DATA_HOME"] = os.path.join(STATE_DIR, "company-data")
os.environ.pop("COMPANY_DOWN_FILE", None)
os.environ.pop("COMPANY_KIT", None)
os.environ.pop("COMPANY_PORT", None)
os.environ.pop("COMPANY_PROGRESS", None)
os.environ.pop("COMPANY_PROGRESS_OPEN", None)
atexit.register(shutil.rmtree, STATE_DIR, ignore_errors=True)
