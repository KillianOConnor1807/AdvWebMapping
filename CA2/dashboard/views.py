# ------------------------------------------------------------
# dashboard pages
# ------------------------------------------------------------

# the map page, the analytics page and the sign-up page
from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db import connection
from django.db.models import Avg, Count, OuterRef, Subquery
from django.shortcuts import redirect, render

from districts.models import District
from gyms.models import Gym, Rating
from transit.models import TransitLine

# o'connell bridge, used as the reference point for city-centre statistics
DUBLIN_CENTRE = Point(-6.2603, 53.3498, srid=4326)
# the distances from each line that gyms are counted within
TRANSIT_BUFFERS_M = (250, 500, 1000)
# the distance bands from the city centre, in km (none = no upper limit)
CENTRE_BANDS_KM = ((0, 2), (2, 5), (5, 10), (10, None))

# nearest luas or dart stop to every gym in one query. the knn operator (<->) uses the gist index to
# pick 5 candidate stops cheaply; the true distance in metres then chooses between them
NEAREST_STOP_SQL = """
    SELECT g.name, s.name, l.name, l.colour, s.metres
    FROM gyms_gym g
    CROSS JOIN LATERAL (
        SELECT c.name, c.line_id, c.metres
        FROM (
            SELECT st.name, st.line_id,
                   ST_Distance(st.location::geography, g.location::geography) AS metres
            FROM transit_transitstop st
            JOIN transit_transitline tl ON tl.id = st.line_id
            WHERE tl.mode <> 'bus'
            ORDER BY st.location <-> g.location
            LIMIT 5
        ) c
        ORDER BY c.metres
        LIMIT 1
    ) s
    JOIN transit_transitline l ON l.id = s.line_id
    ORDER BY s.metres
"""


# ------------------------------------------------------------
# map page
# ------------------------------------------------------------

# the main map page
def index(request):
    return render(request, 'dashboard/index.html', {'total_gyms': Gym.objects.count()})


# ------------------------------------------------------------
# analytics page
# ------------------------------------------------------------

# the average of a list, to 2 decimal places, or none if it's empty
def _avg(values):
    return round(sum(values) / len(values), 2) if values else None


# metres as "850 m" or "2.4 km"
def _fmt_distance(metres):
    return f'{metres / 1000:.1f} km' if metres >= 1000 else f'{round(metres)} m'


# gym statistics built from postgis spatial queries
def analytics(request):
    # point-in-polygon: tag every gym with the district polygon that contains it (one query)
    containing = District.objects.filter(boundary__contains=OuterRef('location'))
    gyms = list(
        Gym.objects.annotate(
            district_code=Subquery(containing.values('code')[:1]),
            district_name=Subquery(containing.values('name')[:1]),
            district_order=Subquery(containing.values('sort_order')[:1]),
            centre_distance=Distance('location', DUBLIN_CENTRE),
        ).order_by('name')
    )
    # gyms that list a price
    priced = [g for g in gyms if g.price_per_month is not None]

    # ① gyms by district: group the gyms by the district they're in
    by_district = {}
    for g in gyms:
        if g.district_code:
            row = by_district.setdefault(g.district_code, {
                'code': g.district_code, 'name': g.district_name, 'order': g.district_order, 'gyms': [],
            })
            row['gyms'].append(g)
    # most gyms first, then in district order
    district_rows = sorted(by_district.values(), key=lambda r: (-len(r['gyms']), r['order']))
    # count, average price and names for each district
    for row in district_rows:
        row['count'] = len(row['gyms'])
        row['avg_price'] = _avg([g.price_per_month for g in row['gyms'] if g.price_per_month is not None])
        row['names'] = ', '.join(g.name for g in row['gyms'])

    # ② transit access: buffer queries around each luas and dart line
    transit_rows, near_any_line = [], set()
    for line in TransitLine.objects.exclude(mode='bus'):
        counts = []
        for metres in TRANSIT_BUFFERS_M:
            ids = set(Gym.objects.filter(location__distance_lte=(line.route, D(m=metres)))
                      .values_list('id', flat=True))
            counts.append(len(ids))
            # remember every gym within 500 m of any line for the summary card
            if metres == 500:
                near_any_line |= ids
        transit_rows.append({'name': line.name, 'colour': line.colour, 'counts': counts})

    # the nearest stop to each gym
    with connection.cursor() as cursor:
        cursor.execute(NEAREST_STOP_SQL)
        nearest_stops = [
            {'gym': gym, 'stop': stop, 'line': line, 'colour': colour, 'label': _fmt_distance(metres)}
            for gym, stop, line, colour, metres in cursor.fetchall()
        ]

    # ③ distance from the city centre, grouped into bands
    bands = []
    for low, high in CENTRE_BANDS_KM:
        in_band = [g for g in gyms if g.centre_distance.km >= low and (high is None or g.centre_distance.km < high)]
        label = f'{low}–{high} km' if high else f'{low}+ km'
        bands.append({'label': label, 'count': len(in_band), 'names': ', '.join(g.name for g in in_band)})
    # bar widths, as a percent of the biggest band
    max_band = max((b['count'] for b in bands), default=0) or 1
    for b in bands:
        b['percent'] = round(100 * b['count'] / max_band)
    # closest to furthest, for the closest and furthest cards
    by_distance = sorted(gyms, key=lambda g: g.centre_distance.m)

    # ④ price and level: how many gyms at each level and their average price
    level_rows = []
    for value, label in Gym.LEVEL_CHOICES:
        at_level = [g for g in gyms if g.level == value]
        level_rows.append({
            'label': label, 'count': len(at_level),
            'avg_price': _avg([g.price_per_month for g in at_level if g.price_per_month is not None]),
        })
    # the cheapest and dearest monthly prices
    cheapest = min((g.price_per_month for g in priced), default=None)
    dearest = max((g.price_per_month for g in priced), default=None)

    # ⑤ ratings: the best rated gyms, and the average across every rating given
    rated = (Gym.objects.annotate(rating_avg=Avg('ratings__stars'), rating_total=Count('ratings'))
             .filter(rating_total__gt=0)
             .order_by('-rating_avg', '-rating_total', 'name')[:10])
    top_rated = []
    for gym in rated:
        top_rated.append({
            'name': gym.name, 'district': gym.district,
            'avg': round(float(gym.rating_avg), 1), 'count': gym.rating_total,
        })
    # the average across every rating given
    overall = Rating.objects.aggregate(average=Avg('stars'), total=Count('id'))
    avg_rating = None
    if overall['average'] is not None:
        avg_rating = round(float(overall['average']), 1)

    # everything the template shows
    context = {
        'summary': {
            'total': len(gyms),
            'avg_price': _avg([g.price_per_month for g in priced]),
            'priced': len(priced),
            'beginner_friendly': sum(g.beginner_friendly for g in gyms),
            'near_transit': len(near_any_line),
            'districts_with_gyms': len(district_rows),
            'districts_total': District.objects.count(),
            'avg_rating': avg_rating,
            'ratings_total': overall['total'],
        },
        'top_rated': top_rated,
        'district_rows': district_rows,
        'transit_buffer_labels': [_fmt_distance(m) for m in TRANSIT_BUFFERS_M],
        'transit_rows': transit_rows,
        'nearest_stops': nearest_stops,
        'bands': bands,
        'closest': by_distance[0] if by_distance else None,
        'farthest': by_distance[-1] if by_distance else None,
        'level_rows': level_rows,
        'cheapest': cheapest,
        'cheapest_names': ', '.join(g.name for g in priced if g.price_per_month == cheapest),
        'dearest': dearest,
        'dearest_names': ', '.join(g.name for g in priced if g.price_per_month == dearest),
        'not_listed': len(gyms) - len(priced),
    }
    return render(request, 'dashboard/analytics.html', context)


# ------------------------------------------------------------
# sign-up page
# ------------------------------------------------------------

# anyone can make a normal account here; it can rate gyms, but only admins can change them
def signup(request):
    # already logged in: nothing to do here
    if request.user.is_authenticated:
        return redirect('dashboard_index')

    # a filled-in form: make the account and log straight in
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('dashboard_index')
    else:
        form = UserCreationForm()

    # bootstrap styling, with fields that failed marked in red
    for name in form.fields:
        css = 'form-control'
        if name in form.errors:
            css += ' is-invalid'
        form.fields[name].widget.attrs['class'] = css
    # lets password managers fill in and save the new account
    form.fields['username'].widget.attrs['autocomplete'] = 'username'
    form.fields['password1'].widget.attrs['autocomplete'] = 'new-password'
    form.fields['password2'].widget.attrs['autocomplete'] = 'new-password'
    return render(request, 'registration/signup.html', {'form': form})
