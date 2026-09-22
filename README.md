# Backend Setup and Architecture Guide

For now, the backend is a boilerplate that showcases how schemas, models, and routers work with a fake database.

## 1. Initial Setup & Virtual Environment

Before we start, you should be at the project root directory:
yeowheng@yh:~/Desktop/sit/2003$

To confirm, type ls (or dir on Windows). You should see these folders:
(.venv) yeowheng@yh:~/Desktop/sit/2003$ ls
README.md  backend  frontend  nosql  sql

Inside the terminal, type the following command to create a virtual environment:
python -m venv .venv

You should see a new folder called .venv appear in the project structure.
What is .venv?

.venv is short for Virtual Environment. It isolates your Python environment purely to this current project.

Imagine one project requires you to use version 1.2 of a library, but another project needs version 1.3. Installing the package globally means you can only have either version 1.2 or 1.3, which leads to issues. The .venv prevents this by keeping dependencies isolated.
Activating the Virtual Environment

To activate this on Windows, type:
.venv\Scripts\activate

If you are on WSL or Linux, type:
source .venv/bin/activate

You should now see (.venv) at the side of your terminal prompt like this:
(.venv) yeowheng@yh:~/Desktop/sit/2003/backend$ 

Next, navigate into the backend by typing cd backend and read the rest of the instructions to understand how the structure works.

before we continue, when you are inside your backend folder, do the command:
python -m pip install -r 'requirements.txt'

what it does is that it installs all the libraries that our project use and its located in requirements.txt

2. Architecture Explanation
schemas/ Folder

This folder models how a response should look. It also models and instructs us on the specific data format we require.

For example, when inserting a disease, it MUST contain the following information:

    Disease name

    Subset of virus

    Description

Schemas act as a helpful way to validate the data we receive from the frontend to ensure consistency. The main use case is to ensure the integrity of the data format. If any of those 3 pieces of information are missing, the data will not be validated, and the queries will fail.

models/ Folder

This folder stores how we want to structure our database.
We can define the table name, fields, data types, primary keys, foreign keys, etc. just like you would in a normal database engine (e.g., MySQL, PostgreSQL), but all in Python.

It uses SQLAlchemy to map what we write specifically in Python and translates it into an engine-recognizable format for the database to execute queries.

For example, our disease_model.py file contains:

class DiseaseDB(Base):
    __tablename__ = "diseases"

    disease_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    disease_name = Column(String, unique=True, index=True)
    disease_description = Column(String)

    __tablename__ = "diseases" translates into CREATE TABLE IF NOT EXISTS once connected to the engine.

    disease_id, disease_name, and disease_description define the fields, data types, and properties of the table.

Use case: We do not need to manually write raw SQL commands to create database tables. We can do it all in Python!

database/ Folder
This is a boilerplate configuration that is ready to be connected to the database engine once Saran is finished.

routers/ Folder

These are literal ROUTERS—they route your API endpoints.
Want to go to /api/data? Create a file in the routers folder, name it data.py, and export the FastAPI router so that we can use it in main.py.

main.py
Located in the backend root directory, this file bridges all the folders together to start the FastAPI instance.

Summary of the flow:

    routers/ structures our API endpoints.

    schemas/ structures our API responses and request bodies (data validation).

    models/ structures our database field names and table names (SQL mapping).

    main.py ties it all together and runs the application.

## Docker

### Prerequisites

Install Docker for your platform and make sure it is running before starting the backend.

| Platform | Required setup | Terminal to use |
| --- | --- | --- |
| macOS | Install [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/), choosing the installer for Apple silicon or Intel. Open Docker Desktop and wait for the engine to start. | Terminal |
| Windows | Install [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) with the WSL 2 backend. Start Docker Desktop and use Linux containers for this project. | PowerShell or Command Prompt |
| WSL 2 | Install Docker Desktop on Windows. In **Settings > Resources > WSL Integration**, enable your Linux distribution and apply the changes. See the [WSL setup guide](https://docs.docker.com/desktop/features/wsl/). | Your WSL terminal, such as Ubuntu |
| Linux | Follow the [Docker Engine installation guide](https://docs.docker.com/engine/install/) for your distribution, including the Docker Compose plugin. Make sure the Docker service is running. | Your Linux terminal |

Verify that Docker and Compose are available:

```bash
docker version
docker compose version
```

### Docker Commands
Run this from project root where compose.yaml is located:
docker compose up -d --build | Starts backend

run "docker compose up -d --build" to apply code changes too

docker compose ps | container status
docker compose logs -f backend | backend logs
docker compose down | stop backend


Backend URLs:
App: http://localhost:7777/
Docs: http://localhost:7777/docs




