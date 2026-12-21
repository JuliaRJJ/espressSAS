"""One shared driver; each request opens its own read session."""
import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase, READ_ACCESS, unit_of_work


@unit_of_work(timeout=10)
def _read(tx, query, parameters):
    return tx.run(query, parameters).data()


class GraphStore:
    def __init__(self):
        load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)
        password = os.getenv('NEO4J_PASSWORD')
        if not password or password == 'replace-with-a-long-local-password':
            raise ValueError('Set NEO4J_PASSWORD in .env')
        self.database = os.getenv('NEO4J_DATABASE', 'neo4j')
        self.driver = GraphDatabase.driver(
            os.getenv('NEO4J_URI', 'bolt://localhost:7687'),
            auth=(os.getenv('NEO4J_USER', 'neo4j'), password),
            connection_timeout=3, connection_acquisition_timeout=5,
            max_transaction_retry_time=0,
        )

    def read(self, query, parameters=None):
        with self.driver.session(database=self.database,
                                 default_access_mode=READ_ACCESS) as session:
            return session.execute_read(_read, query, parameters or {})

    def close(self):
        self.driver.close()
