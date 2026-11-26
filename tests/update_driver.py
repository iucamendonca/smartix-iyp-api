"""Test-only archive selection; production always uses the official HTTPS archive."""
import sys

sys.path.insert(0, '/opt/smartix')
import latest_dump
import supervisor

latest_dump.ARCHIVE = 'http://archive:8080/'
supervisor.main()
