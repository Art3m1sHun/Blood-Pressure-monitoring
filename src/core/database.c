#define _POSIX_C_SOURCE 200809L

#include <stdio.h>
#include <sqlite3.h>
#include <time.h>
#include <sys/stat.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>

#include "bpmon/config.h"
#include "bpmon/database.h"
#include "bpmon/log.h"

/* How many sample inserts share one transaction.  Every commit rewrites whole
 * 4 KB pages on the SD card: at 13 samples (100 ms, chosen for the GUI, which
 * is gone) that was 133 KB/s for 5 KB/s of data, about 11 GB a day.  250 is 2 s
 * at 125 Hz and writes 15 KB/s (both measured on the Pi).
 *
 * It is also how much a power cut can lose, and how long a sample waits before
 * a reader sees it.  The one live reader, the OLED, takes no new sample for 5 s
 * as a stopped sensor, so stay well below that.  Estimates do not wait: they are
 * committed at once. */
#define DB_BATCH_SIZE 250
_Static_assert(DB_BATCH_SIZE <= 3 * (int)BP_FS_HZ,
               "the OLED would report a stopped sensor between two commits");

/* Single-writer state, owned by the storage thread (see database.h). */
static sqlite3_stmt *insert_stmt   = NULL;
static sqlite3      *insert_db     = NULL;
static int           batch_open    = 0;
static int           batch_pending = 0;

sqlite3* db_connect(void)
{
    sqlite3 *db = NULL;

    int rc = sqlite3_open("current_session.db", &db);

    if(rc != SQLITE_OK)
    {
        write_log_format("Cannot open database: %s",
                         db != NULL ? sqlite3_errmsg(db) : "out of memory");

        if(db != NULL)
        {
            sqlite3_close(db);
        }

        return NULL;
    }

    char *err_msg = NULL;

    sqlite3_busy_timeout(db, 3000);

    rc = sqlite3_exec(db, "PRAGMA journal_mode=WAL;", 0, 0, &err_msg);
    if(rc != SQLITE_OK)
    {
        write_log_format("Cannot enable WAL mode: %s",
                         err_msg != NULL ? err_msg : sqlite3_errmsg(db));
        sqlite3_free(err_msg);
        sqlite3_close(db);
        return NULL;
    }

    const char *sql =
        "CREATE TABLE IF NOT EXISTS sensor_data("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "timestamp TEXT NOT NULL,"
        "ecg REAL NOT NULL,"
        "ppg REAL NOT NULL"
        ");";

    rc = sqlite3_exec(db, sql, 0, 0, &err_msg);
    if(rc != SQLITE_OK)
    {
        write_log_format("Cannot create sensor_data table: %s",
                         err_msg != NULL ? err_msg : sqlite3_errmsg(db));
        sqlite3_free(err_msg);
        sqlite3_close(db);
        return NULL;
    }

    const char *bp_sql =
        "CREATE TABLE IF NOT EXISTS bp_estimate("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "timestamp TEXT NOT NULL,"
        "sbp REAL NOT NULL,"
        "dbp REAL NOT NULL,"
        "status TEXT NOT NULL"
        ");";

    rc = sqlite3_exec(db, bp_sql, 0, 0, &err_msg);
    if(rc != SQLITE_OK)
    {
        write_log_format("Cannot create bp_estimate table: %s",
                         err_msg != NULL ? err_msg : sqlite3_errmsg(db));
        sqlite3_free(err_msg);
        sqlite3_close(db);
        return NULL;
    }

    return db;
}

static void batch_end(sqlite3 *db)
{
    if(!batch_open)
    {
        return;
    }

    char *err_msg = NULL;

    if(sqlite3_exec(db, "COMMIT;", 0, 0, &err_msg) != SQLITE_OK)
    {
        write_log_format("Commit failed: %s",
                         err_msg != NULL ? err_msg : sqlite3_errmsg(db));
        sqlite3_free(err_msg);
    }

    batch_open    = 0;
    batch_pending = 0;
}

static int batch_begin(sqlite3 *db)
{
    if(batch_open)
    {
        return 0;
    }

    char *err_msg = NULL;

    if(sqlite3_exec(db, "BEGIN;", 0, 0, &err_msg) != SQLITE_OK)
    {
        write_log_format("Begin failed: %s",
                         err_msg != NULL ? err_msg : sqlite3_errmsg(db));
        sqlite3_free(err_msg);
        return -1;
    }

    batch_open = 1;
    return 0;
}

void db_flush(sqlite3 *db)
{
    if(db == NULL)
    {
        return;
    }

    batch_end(db);

    if(insert_stmt != NULL)
    {
        sqlite3_finalize(insert_stmt);
        insert_stmt = NULL;
        insert_db   = NULL;
    }
}

void db_insert(sqlite3 *db,
               const char *timestamp,
               double ecg,
               double ppg)
{
    if(db == NULL)
    {
        return;
    }

    /* Re-prepare if this is a different connection than the cached statement
     * was compiled against. */
    if(insert_stmt == NULL || insert_db != db)
    {
        if(insert_stmt != NULL)
        {
            sqlite3_finalize(insert_stmt);
            insert_stmt = NULL;
        }

        const char *sql =
            "INSERT INTO sensor_data "
            "(timestamp, ecg, ppg) "
            "VALUES (?, ?, ?)";

        if(sqlite3_prepare_v2(db, sql, -1, &insert_stmt, NULL) != SQLITE_OK)
        {
            write_log_format("Prepare failed: %s", sqlite3_errmsg(db));
            insert_stmt = NULL;
            return;
        }

        insert_db = db;
    }

    if(batch_begin(db) < 0)
    {
        return;
    }

    sqlite3_reset(insert_stmt);
    sqlite3_clear_bindings(insert_stmt);

    sqlite3_bind_text(insert_stmt, 1, timestamp, -1, SQLITE_TRANSIENT);
    sqlite3_bind_double(insert_stmt, 2, ecg);
    sqlite3_bind_double(insert_stmt, 3, ppg);

    if(sqlite3_step(insert_stmt) != SQLITE_DONE)
    {
        write_log_format("Insert failed: %s", sqlite3_errmsg(db));
    }

    if(++batch_pending >= DB_BATCH_SIZE)
    {
        batch_end(db);
    }
}

void db_insert_bp(sqlite3 *db,
                  double sbp,
                  double dbp,
                  const char *status)
{
    if(db == NULL)
    {
        return;
    }

    sqlite3_stmt *stmt = NULL;

    const char *sql =
        "INSERT INTO bp_estimate "
        "(timestamp, sbp, dbp, status) "
        "VALUES (datetime('now','localtime'), ?, ?, ?)";

    if(sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) != SQLITE_OK)
    {
        write_log_format("Prepare (bp) failed: %s", sqlite3_errmsg(db));
        return;
    }

    sqlite3_bind_double(stmt, 1, sbp);
    sqlite3_bind_double(stmt, 2, dbp);
    sqlite3_bind_text(stmt, 3, status, -1, SQLITE_TRANSIENT);

    if(sqlite3_step(stmt) != SQLITE_DONE)
    {
        write_log_format("Insert (bp) failed: %s", sqlite3_errmsg(db));
    }

    sqlite3_finalize(stmt);
}

int db_export_session(sqlite3 *db)
{
    if(db == NULL)
    {
        write_log("Cannot export database: database is not open");
        return -1;
    }

    /* Commit any half-filled batch, otherwise the backup silently omits the
     * tail of the recording. */
    db_flush(db);

    if(mkdir("sessions", 0755) < 0 && errno != EEXIST)
    {
        write_log_format("Cannot create sessions directory: %s",
                         strerror(errno));
        return -1;
    }

    time_t now = time(NULL);

    struct tm t;

    char filename[256];

    if(localtime_r(&now, &t) == NULL)
    {
        write_log("Cannot export database: localtime failed");
        return -1;
    }

    strftime(filename,
             sizeof(filename),
             "sessions/session_%Y%m%d_%H%M%S.db",
             &t);

    char *err_msg = NULL;
    int rc = sqlite3_exec(db, "PRAGMA wal_checkpoint(FULL);", 0, 0, &err_msg);

    if(rc != SQLITE_OK)
    {
        write_log_format("WAL checkpoint failed: %s",
                         err_msg != NULL ? err_msg : sqlite3_errmsg(db));
        sqlite3_free(err_msg);
        return -1;
    }

    sqlite3 *dst = NULL;
    rc = sqlite3_open(filename, &dst);

    if(rc != SQLITE_OK)
    {
        write_log_format("Cannot open export db: %s",
                         dst != NULL ? sqlite3_errmsg(dst) : "out of memory");

        if(dst != NULL)
        {
            sqlite3_close(dst);
        }

        return -1;
    }

    sqlite3_backup *backup =
        sqlite3_backup_init(dst, "main", db, "main");

    if(backup == NULL)
    {
        write_log_format("Database backup init failed: %s",
                         sqlite3_errmsg(dst));
        sqlite3_close(dst);
        return -1;
    }

    rc = sqlite3_backup_step(backup, -1);
    int finish_rc = sqlite3_backup_finish(backup);

    if(rc != SQLITE_DONE || finish_rc != SQLITE_OK)
    {
        write_log_format("Database backup failed: %s",
                         sqlite3_errmsg(dst));
        sqlite3_close(dst);
        return -1;
    }

    sqlite3_close(dst);

    write_log_format("Database exported: %s", filename);

    return 0;
}

void db_remove_current_session_files(void)
{
    remove("current_session.db");
    remove("current_session.db-wal");
    remove("current_session.db-shm");
}
