"""Render an optimizer result as a standalone Leaflet HTML map (via folium).

Convenience for the demo: the same data returned as JSON, drawn on a map with
the route line, start/finish markers, and a priced marker per fuel stop.
"""
import folium


def render_route_map(result: dict) -> str:
    coords_latlng = [(lat, lng) for lng, lat in result['route']['coordinates']]
    start = (result['start']['latitude'], result['start']['longitude'])
    finish = (result['finish']['latitude'], result['finish']['longitude'])

    fmap = folium.Map(location=coords_latlng[len(coords_latlng) // 2],
                      zoom_start=5, tiles='OpenStreetMap')

    folium.PolyLine(coords_latlng, color='#1f6feb', weight=4, opacity=0.8,
                    tooltip=f"{result['total_distance_miles']} mi").add_to(fmap)

    folium.Marker(start, tooltip=f"Start: {result['start']['query']}",
                  icon=folium.Icon(color='green', icon='play')).add_to(fmap)
    folium.Marker(finish, tooltip=f"Finish: {result['finish']['query']}",
                  icon=folium.Icon(color='red', icon='flag')).add_to(fmap)

    for stop in result['fuel_stops']:
        popup = folium.Popup(
            f"<b>#{stop['sequence']} {stop['name']}</b><br>"
            f"{stop['city']}, {stop['state']}<br>"
            f"${stop['price_per_gallon']:.3f}/gal &middot; "
            f"{stop['gallons_purchased']:.1f} gal &middot; "
            f"${stop['segment_cost']:.2f}<br>"
            f"mile {stop['distance_from_start_miles']:.0f}",
            max_width=260)
        folium.Marker((stop['latitude'], stop['longitude']), popup=popup,
                      tooltip=f"#{stop['sequence']} ${stop['price_per_gallon']:.3f}/gal",
                      icon=folium.Icon(color='blue', icon='tint')).add_to(fmap)

    fmap.fit_bounds([start, finish])

    title = (f"<h3 style='font-family:sans-serif;margin:8px'>"
             f"{result['start']['query']} &rarr; {result['finish']['query']} "
             f"&middot; {result['total_distance_miles']} mi &middot; "
             f"${result['total_fuel_cost']:.2f} fuel "
             f"&middot; {result['fuel_stop_count']} stop(s)</h3>")
    fmap.get_root().html.add_child(folium.Element(title))

    return fmap.get_root().render()
