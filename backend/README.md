backend that translates nosql and sql layer to aggregrate dataset for frontend

1. Install postgresql on ur local machine
2. sudo -i -u postgres psql (wsl2)
3. type in the following commands below (copy and paste)

postgres=# CREATE USER "2003" WITH PASSWORD 'ilove2003';

postgres=# CREATE DATABASE postgres;

postgres=# GRANT ALL PRIVILEGES ON DATABASE postgres TO "2003";

postgres=# GRANT ALL ON SCHEMA public TO "2003";