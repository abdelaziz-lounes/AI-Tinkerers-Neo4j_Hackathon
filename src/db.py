import os
from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

def get_driver():
    return GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    )

CONSTRAINTS = [
    "CREATE CONSTRAINT actor_name IF NOT EXISTS FOR (n:Actor) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT org_name IF NOT EXISTS FOR (n:Organization) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT claim_key IF NOT EXISTS FOR (n:Claim) REQUIRE n.key IS UNIQUE",
    "CREATE CONSTRAINT source_title IF NOT EXISTS FOR (n:Source) REQUIRE n.title IS UNIQUE",
]

def init_schema(driver):
    with driver.session() as s:
        for c in CONSTRAINTS:
            s.run(c)
