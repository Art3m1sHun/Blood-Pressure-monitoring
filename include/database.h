#ifndef DATABASE_H
#define DATABASE_H

#include <sqlite3.h>

sqlite3* db_connect();

void db_insert(sqlite3 *db,
               const char *timestamp,
               double ecg,
               double ppg);

int db_export_session(sqlite3 *db);

void db_remove_current_session_files(void);

#endif
