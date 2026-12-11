"""PostgreSQL wall clock for distributed job deadlines and leases."""

from django.db import connection


def database_now():
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        return cursor.fetchone()[0]
