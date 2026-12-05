# Dublin Muay Thai Gym Finder

Advance Web Mapping CA1

## Description and Features
I built a web app for finding Muay Thai gyms around Dublin. The gyms are shown on a Leaflet map along with the Luas Red and Green lines, the DART and the Dublin post districts.

To find gyms , click anywhere on the map. In the "Find gyms near me" card you can search by distance, which uses a radius around your point, or by travel time, which finds the gyms you can actually reach in 5 to 30 minutes by walking, cycling or driving along real roads and paths, quickest first. The walking option also takes a bus, Luas or DART when that gets you there sooner, and those gyms are marked with a bus symbol. To find gyms near public transport, pick a line in the transport card or just click on a line on the map. To see the gyms in a district, choose one from the dropdown. You also search by name.

Admins can add, edit and delete gyms straight from the map, and any logged-in user can rate them. To add a gym, press "Add a gym", click on the map where the gym is and fill in the form. You can drag the green pin if it isn't in quite the right place. To edit or delete a gym, click on its marker and use the buttons in the popup. Each gym's district is worked out automatically from its location when it's saved.

Every gym's popup has a Directions button that draws the walking, cycling or driving route from your chosen point to the gym, with the distance and time, using our own OSRM routing servers that run in Docker alongside the app. There's also a Public transport option that works out the quickest public transport trip from our own transit data: walk to a stop, ride a bus, Luas or DART, change once if that's quicker, then walk to the gym. The walks follow real streets and paths and are drawn dashed, and the part of each line you ride is drawn in that line's colour, with the steps listed in the Results panel.

Gyms can be rated from 1 to 5 stars. Each popup shows the gym's average rating and how many ratings it has, and once you log in you can click the stars to give your own rating, change it or remove it. Each user only gets one rating per gym, and the analytics page shows the top rated gyms.

There's also an analytics page with stats about the gyms, like how many are in each district, how many are near each Luas or DART line, the nearest stop to each gym, and prices by level.

## Setup Instructions

Docker is requierd. Create a .env file in the same folder as compose.yaml with the following variables: POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, DATABASE_HOST, DATABASE_PORT, PGADMIN_DEFAULT_EMAIL, PGADMIN_DEFAULT_PASSWORD and DJANGO_SECRET_KEY.

Then start everything with:

docker compose up -d --build

For bus directions, first download the Dublin Bus GTFS feed from Transport for Ireland (https://www.transportforireland.ie/transitData/Data/GTFS_Dublin_Bus.zip) and save it as data/GTFS_Dublin_Bus.zip. It's around 38 MB, so it isn't in the repository. The seed step imports it automatically if it's there, or you can load it again later with:

docker compose exec web python manage.py import_bus

The directions use our own routing servers (OSRM), which need a map of the Dublin area at data/osm/dublin.osm.pbf. It's made from the OpenStreetMap extract for Ireland from Geofabrik (https://download.geofabrik.de/europe/ireland-and-northern-ireland-latest.osm.pbf, about 420 MB), cut down to the Dublin area (about 65 MB) with osmium. Save the Ireland file in data/osm and run this from the project folder:

docker run --rm -v "${PWD}/data/osm:/data" debian:bookworm-slim sh -c "apt-get update && apt-get install -y osmium-tool && osmium extract --bbox -6.66,53.02,-5.95,53.66 -o /data/dublin.osm.pbf /data/ireland-and-northern-ireland-latest.osm.pbf"

The Ireland file can be deleted afterwards. The first time the routing containers start, they each turn the map into a routing graph for walking, cycling or driving, which takes a minute or two.

When the web container starts it runs the migrations and loads the seed data automatically if the database is empty,  giving you 12 gyms and transport lines. The app runs at http://localhost:8000 and pgAdmin at http://localhost:5050. To look at the database in pgAdmin, add a new server with the host name db, port 5432, and the database details from your .env file.

You'll need an account to add gyms, create with:

docker compose exec web python manage.py createsuperuser

I made a test account with the username: admin and the password: admin123.

Anyone can also make their own account with the "Create one" link on the login page (/accounts/signup/). These are normal accounts, so they can rate gyms but can't add, edit or delete them. To make someone an admin, tick Staff status on their user in Django admin.

The default compose file is set up for production, so gunicorn serves the app, DEBUG is off and the code is built into the image. While I was developing I used the dev compose file instead, which runs Django's development server with DEBUG on and mounts the code so changes show up without rebuilding:

docker compose -f compose.yaml -f compose.dev.yaml up -d --build

### Deploying to Azure

The app is deployed on an Azure for Students virtual machine. The cloud setup uses the same containers plus a compose.prod.yaml file on top, which adds Caddy as a reverse proxy. Caddy gets a free HTTPS certificate from Let's Encrypt automatically and is the only container open to the internet. Port 8000 is no longer published, and pgAdmin only listens on the server itself.

1. In the Azure portal, create an Ubuntu Server 24.04 virtual machine in Sweden Central, size B2als_v2 (2 CPUs, 4 GB of RAM, enough for PostGIS and the three routing servers, and one of the sizes Azure for Students allows), with SSH key login. Allow inbound ports 22, 80 and 443 only.
2. On the VM's overview page, click DNS name and set a name, for example dublingyms, which gives dublingyms.swedencentral.cloudapp.azure.com.
3. SSH in and install Docker and Git:

ssh azureuser@dublingyms.swedencentral.cloudapp.azure.com
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER

The VM only has 4 GB of RAM, so I also added 4 GB of swap space as a safety net for when the routing graphs are built:

sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

Log out and back in so the docker group applies, then clone the project:

git clone https://github.com/KillianOConnor1807/AdvWebMapping.git
cd AdvWebMapping

4. Copy the files that aren't in the repository from your own machine: the .env file, the bus feed and the Dublin map.

scp .env azureuser@dublingyms.swedencentral.cloudapp.azure.com:AdvWebMapping/
scp data/GTFS_Dublin_Bus.zip azureuser@dublingyms.swedencentral.cloudapp.azure.com:AdvWebMapping/data/
ssh azureuser@dublingyms.swedencentral.cloudapp.azure.com mkdir -p AdvWebMapping/data/osm
scp data/osm/dublin.osm.pbf azureuser@dublingyms.swedencentral.cloudapp.azure.com:AdvWebMapping/data/osm/

On the server, add SITE_DOMAIN=dublingyms.swedencentral.cloudapp.azure.com to .env, and use new strong passwords and a new secret key rather than the local ones.

5. Building the routing graphs uses a lot of memory, so build them one at a time before starting everything else. Wait for each one's log to say "running and waiting for requests" before starting the next:

docker compose up -d routing-foot
docker compose logs -f routing-foot

Then do the same for routing-bike and routing-car.

6. Start the rest with the cloud file on top:

docker compose -f compose.yaml -f compose.prod.yaml up -d --build

The site is then at https://dublingyms.swedencentral.cloudapp.azure.com. Caddy gets the certificate on the first request, which takes a few seconds. Create an admin account with docker compose exec web python manage.py createsuperuser.

To open pgAdmin, start an SSH tunnel with ssh -L 5050:localhost:5050 azureuser@dublingyms.swedencentral.cloudapp.azure.com and go to http://localhost:5050 on your own machine.

To deploy a new version, run git pull on the server and then the same up -d --build command.

## Technology Stack

The database is PostgreSQL 16 with PostGIS 3.4. The gyms and stops are stored as Points, the Luas and DART lines as MultiLineStrings and the districts as MultiPolygons, and every spatial column has a GiST index. The district boundaries come from OpenStreetMap. The bus routes and stops come from the Transport for Ireland GTFS feed for Dublin Bus, published as open data by the National Transport Authority. The import command keeps the most common route shape for each route and direction, works out where each stop is along it, and uses the weekday timetable to get each route's average speed and how long you'd usually wait for a bus.

The back end is Django 5.2 using GeoDjango and Django REST Framework, with DRF-GIS to return the data as GeoJSON. Django follows the MVC pattern, with the models holding the data, the URLs and views acting as the controller, and the templates and API responses as the view. In production it runs on gunicorn, and WhiteNoise serves the static files.

The front end uses Leaflet with OpenStreetMap tiles for the map and Bootstrap 5 for the layout, so it works on desktop, tablet and mobile.

Everything runs in Docker, with separate containers for Django, PostGIS, pgAdmin and three OSRM routing servers (one each for walking, cycling and driving) on a custom Docker network with its own subnet (172.28.0.0/24). The database and the routing servers have no public port, so only the other containers can connect to them (the browser gets routes through the Django API), and the data is stored in Docker volumes so it survives restarts.

## Screenshots

**Public transport directions.** The quickest bus, Luas or DART journey to a gym, with each step listed. The walks to and from the stops are shown as dashed purple lines and the ride in orange.

![Public transport directions to Warriors Thai Boxing](screenshots/public-transport-directions.webp)

**Travel-time search and transit lines.** The search panels, with the DART and both Luas lines and their stops drawn on the map, and the legend.

![Search panels with the DART and Luas lines on the map](screenshots/travel-time-search.webp)

**Adding a gym (admins only).** Click the map or drag the green pin to place the gym, then fill in its details.

![Adding a new gym with the green pin](screenshots/add-a-gym.webp)

## Limitations

The Luas and DART lines are drawn as straight lines between the stops, so they don't follow the exact track, and a few of the stop locations are approximate because the wrong coordinates are given on google maps.

The public transport route is only an estimate: it uses average speeds and waits instead of the live timetable, allows at most one change and only looks at stops within 2 km of the start and the gym. The travel time search also ignores traffic, so driving times are for empty roads, and it shows the gyms found rather than a shaded area of everywhere you could reach. The walks to and from the stops are measured along real streets and paths by the walking routing server, so a stop that looks close but is behind a motorway isn't picked. If the routing servers aren't running, the walks fall back to straight lines. The routing map is a snapshot of OpenStreetMap, so it needs to be downloaded again now and then to stay up to date. Only Dublin Bus routes are included, not Go-Ahead Ireland or other operators, and the bus routes aren't drawn on the map because there are over 200 of them. Bus stops still show up on the OpenStreetMap base map when you zoom in, as below.

![A bus stop on the base map when zoomed in](screenshots/bus-stop-zoomed-in.png)

Run locally, the app uses plain HTTP, so the HTTPS security settings are off. On the Azure server they're switched on, because Caddy serves the site over HTTPS (see Deploying to Azure).

## API Documentation

GET /api/gyms/ returns all the gyms, and you can filter them by name, district, level, beginner_friendly, price_min, price_max or search. POST /api/gyms/ adds a new gym, and /api/gyms/{id}/ gets, updates or deletes a single gym. Only admins (staff accounts) can add, edit or delete gyms, and anyone else gets a 403. Normal logged-in users can rate gyms but can't change them.

Every gym also comes with avg_rating, rating_count and my_rating (your own rating if you're logged in). POST /api/gyms/{id}/rate/ with {"stars": 4} sets or changes your rating and DELETE on the same URL removes it. Both need you to be logged in, and stars has to be a whole number from 1 to 5. The database also enforces this with a check constraint and a unique constraint, so a user can't have two ratings for the same gym.

The spatial endpoints are GET /api/gyms/nearby/?lat=53.35&lng=-6.26&distance=5, a proximity search for gyms within a distance in kilometres, GET /api/gyms/near_line/?line=1&distance=500, a buffer search for gyms within a distance in metres of a transit line, and POST /api/gyms/within_bounds/, which takes west, south, east and north values and returns the gyms inside that box. GET /api/gyms/{id}/transit_route/?lat=53.35&lng=-6.26 returns the quickest public transport trip to a gym (walk, one or two bus, Luas or DART rides, walk), using ST_LineLocatePoint to find where each stop sits along the line and ST_LineSubstring to cut out the part you ride. The transit line and stop lists leave out the bus routes unless you ask for them with ?mode=bus or ?line=id. GET /api/route/foot/?from_lat=53.34&from_lng=-6.26&to_lat=53.35&to_lng=-6.25 returns a walking route along real roads from our own routing server (use bike or car instead of foot for cycling or driving), with its distance in metres, time in seconds and the line as GeoJSON. It returns a 503 error if the routing server isn't running. GET /api/gyms/reachable/?lat=53.35&lng=-6.26&mode=foot&minutes=15 returns the gyms you can get to within that many minutes (1 to 60) by foot, bike or car, quickest first, with travel_seconds, travel_metres and travel_by on each. For foot it also works out the public transport journey to every gym that's more than a 10 minute walk away and uses it when it's quicker (travel_by is then transit and travel_metres is empty), which makes walking searches take a couple of seconds. It first uses ST_DWithin to rule out gyms too far away to reach in time even in a straight line, then asks our own routing server for the real travel time to the rest in one table request, and returns a 503 error if the routing server isn't running. GET /api/gyms/{id}/district/ uses a point-in-polygon query to return the district a gym is in, and GET /api/gyms/statistics/ returns a few totals.

GET /api/transit/lines/, /api/transit/stops/ and /api/districts/ return the lines, stops and districts as GeoJSON. If the input is invalid you get a 400 with a message saying what's wrong, and the API is limited to 100 requests a minute if you're not logged in.
