#ifndef BPMON_DATABASE_H
#define BPMON_DATABASE_H

#include <sqlite3.h>

/* Opens (creating if needed) current_session.db in WAL mode and ensures both
 * schemas exist.  Returns NULL on failure. */
sqlite3* db_connect(void);

/*
 * Appends one conditioned sample.
 *
 * Inserts are batched into an explicit transaction and backed by a cached
 * prepared statement.  At 125 Hz the previous prepare/step/finalize per sample
 * in autocommit mode meant a statement compile and a WAL commit per sample.
 *
 * NOT thread-safe: the cached statement is module state and assumes a single
 * writer (the storage thread).  Other threads must use their own connection.
 */
void db_insert(sqlite3 *db,
               const char *timestamp,
               double ecg,
               double ppg);

/* Commits whatever the current batch holds.  Called on shutdown and before
 * exporting; safe to call with no batch open. */
void db_flush(sqlite3 *db);

/* Appends one model estimate with the SQI of the window it came from.
 * Self-contained (prepares and finalises per call) because it runs about once
 * every two seconds. */
void db_insert_bp(sqlite3 *db,
                  double sbp,
                  double dbp,
                  const char *status,
                  double sqi);

/* Appends the quality verdict of one assessed window, accepted or not.  Every
 * window the model was asked about gets a row, so a rejected stretch is
 * visible (and the rejection rate reportable) rather than a silent gap in
 * bp_estimate.  NaN SQIs (sqi_ecg on the PPG-only model) are stored as NULL;
 * `reason` is "" for an accepted window. */
void db_insert_quality(sqlite3 *db,
                       double sqi,
                       double sqi_ecg,
                       double sqi_ppg,
                       int accepted,
                       const char *reason);

int db_export_session(sqlite3 *db);

void db_remove_current_session_files(void);

#endif
