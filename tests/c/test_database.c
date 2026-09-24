/*
 * Storage layer.  Runs against a real SQLite file in a scratch directory
 * because the behaviour worth testing -- that batched inserts are actually
 * durable, and that an export contains the whole recording -- only exists at
 * the file level.
 */

#define _POSIX_C_SOURCE 200809L

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <unistd.h>

#include "test_harness.h"

#include "bpmon/database.h"

/* The log module writes to the gateway's FIFO; with no reader it degrades to
 * a no-op, which is what we want here.  It needs the mutex the gateway owns. */
pthread_mutex_t log_mutex = PTHREAD_MUTEX_INITIALIZER;

static int row_count(sqlite3 *db, const char *table)
{
    char sql[128];
    snprintf(sql, sizeof(sql), "SELECT COUNT(*) FROM %s;", table);

    sqlite3_stmt *stmt = NULL;

    if(sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) != SQLITE_OK)
    {
        return -1;
    }

    int count = -1;

    if(sqlite3_step(stmt) == SQLITE_ROW)
    {
        count = sqlite3_column_int(stmt, 0);
    }

    sqlite3_finalize(stmt);

    return count;
}

static void test_connect_creates_both_schemas(void)
{
    sqlite3 *db = db_connect();

    CHECK(db != NULL);

    if(db == NULL)
    {
        return;
    }

    /* Both tables must exist even before anything is written, otherwise the
     * first estimate would be lost to a "no such table" error. */
    CHECK_EQ_INT(0, row_count(db, "sensor_data"));
    CHECK_EQ_INT(0, row_count(db, "bp_estimate"));
    CHECK_EQ_INT(0, row_count(db, "window_quality"));

    sqlite3_close(db);
    db_remove_current_session_files();
}

static void test_batched_inserts_are_all_durable(void)
{
    sqlite3 *db = db_connect();

    CHECK(db != NULL);

    if(db == NULL)
    {
        return;
    }

    /* Deliberately not a multiple of the batch size: the remainder is exactly
     * what an un-flushed batch would silently drop. */
    const int n = 1000 + 37;

    for(int i = 0; i < n; i++)
    {
        char ts[32];
        snprintf(ts, sizeof(ts), "%d.000000000", i);
        db_insert(db, ts, i * 0.001, i * 0.002);
    }

    db_flush(db);

    CHECK_EQ_INT(n, row_count(db, "sensor_data"));

    sqlite3_close(db);
    db_remove_current_session_files();
}

static void test_bp_estimates_are_stored(void)
{
    sqlite3 *db = db_connect();

    CHECK(db != NULL);

    if(db == NULL)
    {
        return;
    }

    db_insert_bp(db, 118.5, 76.2, "calibrated", 0.83);
    db_insert_bp(db, 121.0, 78.0, "population", 0.61);

    CHECK_EQ_INT(2, row_count(db, "bp_estimate"));

    sqlite3_stmt *stmt = NULL;
    CHECK(sqlite3_prepare_v2(db,
              "SELECT sbp, dbp, status, sqi FROM bp_estimate ORDER BY id LIMIT 1;",
              -1, &stmt, NULL) == SQLITE_OK);

    if(stmt != NULL && sqlite3_step(stmt) == SQLITE_ROW)
    {
        CHECK_NEAR(118.5, sqlite3_column_double(stmt, 0), 1e-9);
        CHECK_NEAR(76.2,  sqlite3_column_double(stmt, 1), 1e-9);
        CHECK_EQ_INT(0, strcmp("calibrated",
                               (const char*)sqlite3_column_text(stmt, 2)));
        CHECK_NEAR(0.83, sqlite3_column_double(stmt, 3), 1e-9);
    }
    else
    {
        CHECK(0);
    }

    sqlite3_finalize(stmt);
    sqlite3_close(db);
    db_remove_current_session_files();
}

static void test_window_quality_is_stored(void)
{
    sqlite3 *db = db_connect();

    CHECK(db != NULL);

    if(db == NULL)
    {
        return;
    }

    /* An accepted ECG+PPG window, then a rejected PPG-only one whose ECG
     * SQI is NaN: that must land as NULL, not as a number. */
    db_insert_quality(db, 0.9, 0.95, 0.9, 1, "");
    db_insert_quality(db, 0.12, NAN, 0.12, 0, "PPG shows no regular heartbeat");

    CHECK_EQ_INT(2, row_count(db, "window_quality"));

    sqlite3_stmt *stmt = NULL;
    CHECK(sqlite3_prepare_v2(db,
              "SELECT sqi, sqi_ecg IS NULL, accepted, reason "
              "FROM window_quality ORDER BY id DESC LIMIT 1;",
              -1, &stmt, NULL) == SQLITE_OK);

    if(stmt != NULL && sqlite3_step(stmt) == SQLITE_ROW)
    {
        CHECK_NEAR(0.12, sqlite3_column_double(stmt, 0), 1e-9);
        CHECK_EQ_INT(1, sqlite3_column_int(stmt, 1));
        CHECK_EQ_INT(0, sqlite3_column_int(stmt, 2));
        CHECK_EQ_INT(0, strcmp("PPG shows no regular heartbeat",
                               (const char*)sqlite3_column_text(stmt, 3)));
    }
    else
    {
        CHECK(0);
    }

    sqlite3_finalize(stmt);
    sqlite3_close(db);
    db_remove_current_session_files();
}

static void test_export_includes_unflushed_tail(void)
{
    sqlite3 *db = db_connect();

    CHECK(db != NULL);

    if(db == NULL)
    {
        return;
    }

    /* Fewer rows than one batch, so nothing has been committed yet when the
     * export runs.  db_export_session must flush first. */
    const int n = 10;

    for(int i = 0; i < n; i++)
    {
        char ts[32];
        snprintf(ts, sizeof(ts), "%d.0", i);
        db_insert(db, ts, i, i);
    }

    CHECK_EQ_INT(0, db_export_session(db));

    sqlite3_close(db);
    db_remove_current_session_files();

    /* Find the file the export just produced and count its rows. */
    FILE *p = popen("ls -1t data/raw/sessions/session_*.db 2>/dev/null | head -1", "r");
    CHECK(p != NULL);

    char path[512] = {0};

    if(p != NULL)
    {
        if(fgets(path, sizeof(path), p) != NULL)
        {
            path[strcspn(path, "\n")] = '\0';
        }
        pclose(p);
    }

    CHECK(path[0] != '\0');

    if(path[0] != '\0')
    {
        sqlite3 *exported = NULL;
        CHECK(sqlite3_open(path, &exported) == SQLITE_OK);
        CHECK_EQ_INT(n, row_count(exported, "sensor_data"));
        sqlite3_close(exported);
        remove(path);
    }
}

static void test_null_database_is_tolerated(void)
{
    /* The gateway keeps acquiring when the database is unavailable; these
     * must not dereference NULL. */
    db_insert(NULL, "0.0", 1.0, 2.0);
    db_insert_bp(NULL, 120.0, 80.0, "population", 0.7);
    db_insert_quality(NULL, 0.1, 0.1, 0.1, 0, "noise");
    db_flush(NULL);
    CHECK_EQ_INT(-1, db_export_session(NULL));
}

int main(void)
{
    RUN(test_connect_creates_both_schemas);
    RUN(test_batched_inserts_are_all_durable);
    RUN(test_bp_estimates_are_stored);
    RUN(test_window_quality_is_stored);
    RUN(test_export_includes_unflushed_tail);
    RUN(test_null_database_is_tolerated);

    return test_summary("database");
}
