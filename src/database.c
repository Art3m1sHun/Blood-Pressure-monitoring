#include <stdio.h>
#include <sqlite3.h>
#include <time.h>
#include <sys/stat.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>

#include "database.h"
#include "log.h"

sqlite3* db_connect()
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

    return db;
}

void db_insert(sqlite3 *db,
               const char *timestamp,
               double ecg,
               double ppg)
{
    sqlite3_stmt *stmt;

    const char *sql =
        "INSERT INTO sensor_data "
        "(timestamp, ecg, ppg) "
        "VALUES (?, ?, ?)";

    if(sqlite3_prepare_v2(db,
                          sql,
                          -1,
                          &stmt,
                          NULL) != SQLITE_OK)
    {
        write_log_format("Prepare failed: %s\n",
               sqlite3_errmsg(db));

        return;
    }

    sqlite3_bind_text(stmt,
                      1,
                      timestamp,
                      -1,
                      SQLITE_TRANSIENT);

    sqlite3_bind_double(stmt,
                        2,
                        ecg);

    sqlite3_bind_double(stmt,
                        3,
                        ppg);

    if(sqlite3_step(stmt) != SQLITE_DONE)
    {
        write_log_format("Insert failed: %s\n",
               sqlite3_errmsg(db));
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

    if(mkdir("sessions", 0777) < 0 && errno != EEXIST)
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

    write_log_format("Database exported: %s\n",
           filename);

    return 0;
}

void db_remove_current_session_files(void)
{
    remove("current_session.db");
    remove("current_session.db-wal");
    remove("current_session.db-shm");
}
