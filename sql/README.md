foreseeable job scope:
the package that handles SQL relational database stuff

- task:
1. Install postgresql on ur local machine
- sudo apt-get install postgresql

2. sudo -i -u postgres psql (wsl2)
3. type in the following commands below (copy and paste)

postgres=# CREATE USER "2003" WITH PASSWORD 'ilove2003';

postgres=# CREATE DATABASE postgres;

postgres=# GRANT ALL PRIVILEGES ON DATABASE postgres TO "2003";

postgres=# GRANT ALL ON SCHEMA public TO "2003";

after finishing the above step, create the disease_wiki database
# 1. Create the database (running as the Linux 'postgres' user)
sudo -u postgres psql -c "CREATE DATABASE disease_wiki;"
-- pasword u enter here will be your local desktop password

# 2. Grant full database access to the PostgreSQL user "2003"
sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE disease_wiki TO \"2003\";"

# 3. Grant schema permissions so the user can create and modify tables
sudo -u postgres psql -d disease_wiki -c "GRANT ALL ON SCHEMA public TO \"2003\";"

# 4. Import datasets given by Saran
psql -U 2003 -h localhost -d disease_wiki -f disease_wiki.sql
NOTE: -f disease_wiki.sql should be the full file path! If disease_wiki.sql is in C:/Users/yeowheng/Desktop, 
-f should be C:/Users/yeowheng/Desktop/disease_wiki.sql

