# Excel files

Read and write .xlsx workbooks locally with openpyxl.

- excel_read(path, sheet?, max_rows?) returns rows; excel_write(path, rows, sheet?) writes a sheet (undo-able).
- Rows are arrays of cell values; the first row is usually the header. Read the file back after writing to verify.
