from adapters.sheetsAdapter import SheetsAdapter
from tests.inmemory_sheets import InMemorySheetsAdapter
import os
from settings import settings
from data.memory.duckdb_store import DuckDBStore
from adapters.driveAdapter import DriveAdapter

ENV = settings.ENV

sheets_adapter = SheetsAdapter() if ENV == 'prod' else InMemorySheetsAdapter()
duckdb_supervisor = DuckDBStore()
drive_adapter = DriveAdapter()

def get_drive():
    return drive_adapter

def get_sheets():
    return sheets_adapter

def get_supervisor():
    return duckdb_supervisor