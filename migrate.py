#!/usr/bin/env python3
"""
Simple migration runner to run migrate.sql against DATABASE_URL
"""
import os, psycopg2, sys
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    print("Please set DATABASE_URL")
    sys.exit(1)

with open("migrate.sql","r") as f:
    sql = f.read()

conn = psycopg2.connect(DATABASE_URL)
cur = conn.cursor()
cur.execute(sql)
conn.commit()
cur.close()
conn.close()
print("Migration applied.")
