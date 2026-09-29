foreseeable job scope:
the package that handles SQL relational database stuff

- task:
1. Install postgresql on ur local machine
- sudo apt-get install postgresql

2. sudo -i -u postgres psql (wsl2)

3. type in the following commands below (copy and paste)
    postgres=# CREATE USER "2003" WITH PASSWORD 'ilove2003';
    postgres=# CREATE DATABASE disease_wiki;
    postgres=# GRANT ALL PRIVILEGES ON DATABASE disease_wiki TO "2003";
    postgres=# GRANT ALL ON SCHEMA public TO "2003";

4. Import datasets given by Saran
psql -U 2003 -h localhost -d disease_wiki -f disease_wiki.sql
NOTE: -f disease_wiki.sql should be the full file path! If disease_wiki.sql is in C:/Users/yeowheng/Desktop, 
-f should be C:/Users/yeowheng/Desktop/disease_wiki.sql

