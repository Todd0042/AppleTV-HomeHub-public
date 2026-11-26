"""Local mock upstream servers (TMDB, YouTube HTML, iTunes, Watchmode, Image CDN) for E2E tests."""

from __future__ import annotations

import json
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import HTMLResponse

# Minimal valid 1x1 JPEG bytes
_SAMPLE_JPG = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000ffdb0043000302020302020303030304030304050805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b1016101113141515150c0f171816141812141514ffc0000b080001000101011100ffc40014000100000000000000000000000000000009ffc40014100100000000000000000000000000000000ffda0008010100003f00d2cf20ffd9"
)


def create_mock_upstream_app() -> FastAPI:
    """Create a deterministic local HTTP server emulating TMDB, YouTube, iTunes, and Watchmode."""
    app = FastAPI(title="MockUpstreamMetadata")

    movies = [
        {
            "id": 603,
            "title": "The Matrix",
            "original_title": "The Matrix",
            "overview": "A computer hacker learns about the true nature of reality.",
            "release_date": "1999-03-31",
            "genre_ids": [28, 878],
            "genres": [{"id": 28, "name": "Action"}, {"id": 878, "name": "Sci-Fi"}],
            "vote_average": 8.2,
            "vote_count": 25000,
            "popularity": 95.4,
            "runtime": 136,
            "poster_path": "/matrix_poster.jpg",
            "backdrop_path": "/matrix_backdrop.jpg",
            "release_dates": {
                "results": [
                    {
                        "iso_3166_1": "US",
                        "release_dates": [
                            {"type": 3, "certification": "R", "descriptors": ["Violence", "Strong Language"]}
                        ],
                    }
                ]
            },
            "keywords": {"keywords": [{"id": 1, "name": "martial arts"}, {"id": 2, "name": "shootout"}]},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/movie/603/watch",
                    "flatrate": [{"provider_id": 386, "provider_name": "Peacock"}],
                    "buy": [{"provider_id": 2, "provider_name": "Apple TV"}],
                }
            },
        },
        {
            "id": 550,
            "title": "Neon Horizon",
            "original_title": "Neon Horizon",
            "overview": "An atmospheric sci-fi thriller streamed across the household.",
            "release_date": "2024-06-14",
            "genre_ids": [53, 878],
            "genres": [{"id": 53, "name": "Thriller"}, {"id": 878, "name": "Sci-Fi"}],
            "vote_average": 7.6,
            "vote_count": 4100,
            "popularity": 88.2,
            "runtime": 118,
            "poster_path": "/neon_poster.jpg",
            "backdrop_path": "/neon_backdrop.jpg",
            "release_dates": {
                "results": [
                    {
                        "iso_3166_1": "US",
                        "release_dates": [
                            {"type": 3, "certification": "PG-13", "descriptors": ["Suggestive Dialogue"]}
                        ],
                    }
                ]
            },
            "keywords": {"keywords": [{"id": 3, "name": "futuristic"}]},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/movie/550/watch",
                    "flatrate": [{"provider_id": 8, "provider_name": "Netflix"}],
                    "free": [{"provider_id": 73, "provider_name": "Tubi"}],
                }
            },
        },
        {
            "id": 901,
            "title": "Midnight Cut",
            "original_title": "Midnight Cut",
            "overview": "An uncompromised director's cut rated above R.",
            "release_date": "2022-11-04",
            "genre_ids": [18],
            "genres": [{"id": 18, "name": "Drama"}],
            "vote_average": 7.1,
            "vote_count": 900,
            "popularity": 61.0,
            "runtime": 124,
            "poster_path": "/midnight_poster.jpg",
            "backdrop_path": "/midnight_backdrop.jpg",
            "release_dates": {
                "results": [
                    {
                        "iso_3166_1": "US",
                        "release_dates": [
                            {"type": 3, "certification": "NC-17", "descriptors": ["Nudity"]}
                        ],
                    }
                ]
            },
            "keywords": {"keywords": []},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/movie/901/watch",
                    "flatrate": [{"provider_id": 8, "provider_name": "Netflix"}],
                }
            },
        },
    ]

    shows = [
        {
            "id": 1396,
            "name": "Signal Valley",
            "original_name": "Signal Valley",
            "overview": "Engineers debug a mysterious local signal on a mountain ridge.",
            "first_air_date": "2023-02-10",
            "genre_ids": [18, 878],
            "genres": [{"id": 18, "name": "Drama"}, {"id": 878, "name": "Sci-Fi"}],
            "vote_average": 8.9,
            "vote_count": 12000,
            "popularity": 120.5,
            "number_of_seasons": 2,
            "poster_path": "/signal_poster.jpg",
            "backdrop_path": "/signal_backdrop.jpg",
            "content_ratings": {
                "results": [
                    {"iso_3166_1": "US", "rating": "TV-14", "descriptors": ["V", "L"]}
                ]
            },
            "keywords": {"results": [{"id": 10, "name": "suspense"}]},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/tv/1396/watch",
                    "flatrate": [{"provider_id": 8, "provider_name": "Netflix"}],
                }
            },
        },
        {
            "id": 2001,
            "name": "Galaxy Harbor",
            "original_name": "Galaxy Harbor",
            "overview": "A deep-space dockyard crew navigates strange arrivals.",
            "first_air_date": "2025-01-19",
            "genre_ids": [10765],
            "genres": [{"id": 10765, "name": "Sci-Fi & Fantasy"}],
            "vote_average": 8.1,
            "vote_count": 3200,
            "popularity": 79.0,
            "number_of_seasons": 1,
            "poster_path": "/galaxy_poster.jpg",
            "backdrop_path": "/galaxy_backdrop.jpg",
            "content_ratings": {
                "results": [
                    {"iso_3166_1": "US", "rating": "TV-PG", "descriptors": []}
                ]
            },
            "keywords": {"results": [{"id": 11, "name": "space opera"}]},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/tv/2001/watch",
                    "flatrate": [{"provider_id": 386, "provider_name": "Peacock"}],
                }
            },
        },
    ]

    remote_movies = [
        {
            "id": 777,
            "title": "Arrival Protocol",
            "original_title": "Arrival Protocol",
            "overview": "A deep-field comms team decodes a signal not yet in the local catalog.",
            "release_date": "2025-04-18",
            "genre_ids": [18, 878],
            "genres": [{"id": 18, "name": "Drama"}, {"id": 878, "name": "Sci-Fi"}],
            "vote_average": 8.4,
            "vote_count": 1850,
            "popularity": 74.0,
            "runtime": 114,
            "poster_path": "/arrival_poster.jpg",
            "backdrop_path": "/arrival_backdrop.jpg",
            "release_dates": {
                "results": [
                    {
                        "iso_3166_1": "US",
                        "release_dates": [
                            {"type": 3, "certification": "PG-13", "descriptors": ["Violence"]}
                        ],
                    }
                ]
            },
            "keywords": {"keywords": [{"id": 77, "name": "first contact"}]},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/movie/777/watch",
                    "flatrate": [{"provider_id": 386, "provider_name": "Peacock"}],
                    "buy": [{"provider_id": 2, "provider_name": "Apple TV"}],
                }
            },
        },
    ]

    remote_shows = [
        {
            "id": 888,
            "name": "Horizon Station",
            "original_name": "Horizon Station",
            "overview": "Orbital traffic controllers track anomalous warp signatures across sectors.",
            "first_air_date": "2024-09-12",
            "genre_ids": [10765],
            "genres": [{"id": 10765, "name": "Sci-Fi & Fantasy"}],
            "vote_average": 8.6,
            "vote_count": 2900,
            "popularity": 81.5,
            "number_of_seasons": 2,
            "poster_path": "/horizon_poster.jpg",
            "backdrop_path": "/horizon_backdrop.jpg",
            "content_ratings": {
                "results": [
                    {"iso_3166_1": "US", "rating": "TV-14", "descriptors": ["Suggestive Dialogue"]}
                ]
            },
            "keywords": {"results": [{"id": 88, "name": "space station"}]},
            "providers": {
                "US": {
                    "link": "https://www.themoviedb.org/tv/888/watch",
                    "flatrate": [{"provider_id": 8, "provider_name": "Netflix"}],
                }
            },
        },
    ]

    all_movies = movies + remote_movies
    all_shows = shows + remote_shows

    @app.get("/tmdb/discover/movie")
    def tmdb_discover_movie(page: int = 1):
        return {"page": page, "total_pages": 1, "results": movies if page == 1 else []}

    @app.get("/tmdb/discover/tv")
    def tmdb_discover_tv(page: int = 1):
        return {"page": page, "total_pages": 1, "results": shows if page == 1 else []}

    @app.get("/tmdb/search/movie")
    def tmdb_search_movie(query: str = ""):
        q = query.lower()
        hits = [{**m, "media_type": "movie"} for m in all_movies if q in m["title"].lower()]
        return {"page": 1, "results": hits}

    @app.get("/tmdb/search/tv")
    def tmdb_search_tv(query: str = ""):
        q = query.lower()
        hits = [{**s, "media_type": "tv"} for s in all_shows if q in s["name"].lower()]
        return {"page": 1, "results": hits}

    @app.get("/tmdb/search/multi")
    def tmdb_search_multi(query: str = ""):
        q = query.lower()
        hits = []
        for m in all_movies:
            if q in m["title"].lower():
                hits.append({**m, "media_type": "movie"})
        for s in all_shows:
            if q in s["name"].lower():
                hits.append({**s, "media_type": "tv"})
        return {"page": 1, "results": hits}

    @app.get("/tmdb/movie/{tmdb_id}")
    def tmdb_movie_detail(tmdb_id: int):
        item = next((m for m in all_movies if m["id"] == tmdb_id), all_movies[0])
        return {
            **item,
            "watch/providers": {"results": item["providers"]},
            "external_ids": {"imdb_id": f"tt{tmdb_id:07d}"},
        }

    @app.get("/tmdb/tv/{tmdb_id}")
    def tmdb_tv_detail(tmdb_id: int):
        item = next((s for s in all_shows if s["id"] == tmdb_id), all_shows[0])
        return {
            **item,
            "watch/providers": {"results": item["providers"]},
            "external_ids": {"imdb_id": f"tt{tmdb_id:07d}"},
        }

    @app.get("/tmdb/{media_type}/{tmdb_id}/external_ids")
    def tmdb_external_ids(media_type: str, tmdb_id: int):
        return {"id": tmdb_id, "imdb_id": f"tt{tmdb_id:07d}"}

    @app.get("/tmdb/tv/{tmdb_id}/season/{season_num}")
    def tmdb_tv_season(tmdb_id: int, season_num: int):
        return {
            "id": tmdb_id * 100 + season_num,
            "season_number": season_num,
            "episodes": [
                {
                    "id": tmdb_id * 1000 + season_num * 10 + 1,
                    "episode_number": 1,
                    "name": f"Season {season_num} Premiere",
                    "overview": f"Opening episode of season {season_num}.",
                    "still_path": "/ep1_still.jpg",
                    "runtime": 48,
                    "air_date": "2024-03-01",
                },
                {
                    "id": tmdb_id * 1000 + season_num * 10 + 2,
                    "episode_number": 2,
                    "name": f"The Resonance (S{season_num})",
                    "overview": f"Second episode of season {season_num}.",
                    "still_path": "/ep2_still.jpg",
                    "runtime": 52,
                    "air_date": "2024-03-08",
                },
            ],
        }

    @app.get("/images/{size}/{filename}")
    def tmdb_image(size: str, filename: str):
        return Response(content=_SAMPLE_JPG, media_type="image/jpeg")

    @app.get("/youtube/results")
    def youtube_results(search_query: str = Query(default="")):
        yt_data = {
            "contents": {
                "twoColumnSearchResultsRenderer": {
                    "primaryContents": {
                        "sectionListRenderer": {
                            "contents": [
                                {
                                    "itemSectionRenderer": {
                                        "contents": [
                                            {
                                                "videoRenderer": {
                                                    "videoId": "CachyOS123",
                                                    "title": {"runs": [{"text": f"{search_query} — Deep Dive Tour"}]},
                                                    "ownerText": {"runs": [{"text": "Linux Living Room"}]},
                                                    "lengthText": {"simpleText": "14:22"},
                                                    "shortViewCountText": {"simpleText": "142K views"},
                                                    "thumbnail": {
                                                        "thumbnails": [{"url": "https://i.ytimg.com/vi/CachyOS123/hqdefault.jpg"}]
                                                    },
                                                }
                                            }
                                        ]
                                    }
                                }
                            ]
                        }
                    }
                }
            }
        }
        html = f"<html><body><script>var ytInitialData = {json.dumps(yt_data)};</script></body></html>"
        return HTMLResponse(content=html)

    @app.get("/itunes/search")
    def itunes_search(term: str = ""):
        return {
            "resultCount": 1,
            "results": [
                {
                    "trackName": term,
                    "trackViewUrl": f"https://tv.apple.com/us/movie/{term.lower().replace(' ', '-')}/umc.cmc.test123",
                    "releaseDate": "1999-03-31T08:00:00Z",
                }
            ],
        }

    @app.get("/watchmode/search/")
    def watchmode_search(search_field: str = "", search_value: str = ""):
        if search_field not in {"tmdb_movie_id", "tmdb_tv_id", "imdb_id", "name"}:
            return Response(
                content=json.dumps({"success": False, "statusCode": 400, "statusMessage": "Invalid search_field"}),
                status_code=400,
                media_type="application/json",
            )
        wm_by_tmdb = {
            "777": 990777,
            "888": 990888,
            "901": 990901,
            "2001": 992001,
        }
        return {"title_results": [{"id": wm_by_tmdb.get(search_value, 991396), "name": search_value}]}

    @app.get("/watchmode/title/{wm_id}/sources/")
    def watchmode_sources(wm_id: int):
        if wm_id == 990901:
            return [
                {
                    "source_id": 203,
                    "name": "Netflix",
                    "type": "sub",
                    "tvos_url": "Deeplinks available for paid plans only.",
                    "ios_url": "Deeplinks available for paid plans only.",
                    "web_url": f"https://www.netflix.com/title/{wm_id}",
                },
            ]
        return [
            {
                "source_id": 203,
                "name": "Netflix",
                "type": "sub",
                "tvos_url": f"nflx://www.netflix.com/watch/{wm_id}",
                "ios_url": f"nflx://www.netflix.com/watch/{wm_id}",
                "web_url": f"https://www.netflix.com/title/{wm_id}",
            },
            {
                "source_id": 389,
                "name": "Peacock",
                "type": "sub",
                "tvos_url": "Deeplinks available for paid plans only.",
                "ios_url": "Deeplinks available for paid plans only.",
                "web_url": f"https://www.peacocktv.com/watch/{wm_id}",
            },
            {
                "source_id": 371,
                "name": "AppleTV+",
                "type": "sub",
                "tvos_url": "Deeplinks available for paid plans only.",
                "ios_url": "Deeplinks available for paid plans only.",
                "web_url": "https://tv.apple.com/",
            },
            {
                "source_id": 349,
                "name": "AppleTV",
                "type": "buy",
                "tvos_url": "Deeplinks available for paid plans only.",
                "ios_url": "Deeplinks available for paid plans only.",
                "web_url": f"https://tv.apple.com/us/show/galaxy-harbor/umc.cmc.galaxy{wm_id}",
            },
            {
                "source_id": 296,
                "name": "Tubi TV",
                "type": "free",
                "tvos_url": "Deeplinks available for paid plans only.",
                "ios_url": "Deeplinks available for paid plans only.",
                "web_url": f"https://tubitv.com/movies/{wm_id}",
            },
        ]

    @app.get("/dtdd/dddsearch")
    def dtdd_search(request: Request, imdb: str = "", q: str = ""):
        if not request.headers.get("X-API-KEY"):
            return Response(status_code=401, content="Missing X-API-KEY")
        if imdb == "tt0000603" or "matrix" in q.lower():
            return {"items": [{"id": 6030, "name": "The Matrix", "imdbId": "tt0000603", "releaseYear": 1999}]}
        if imdb == "tt0000777" or "arrival" in q.lower():
            return {"items": [{"id": 7770, "name": "Arrival Protocol", "imdbId": "tt0000777", "releaseYear": 2025}]}
        if imdb == "tt0000888" or "horizon station" in q.lower():
            return {"items": [{"id": 8880, "name": "Horizon Station", "imdbId": "tt0000888", "releaseYear": 2024}]}
        return {"items": []}

    @app.get("/dtdd/media/{dtdd_id}")
    def dtdd_media(dtdd_id: int, request: Request):
        if not request.headers.get("X-API-KEY"):
            return Response(status_code=401, content="Missing X-API-KEY")
        if dtdd_id == 6030:
            return {
                "item": {"id": 6030, "name": "The Matrix", "imdbId": "tt0000603"},
                "topicItemStats": [
                    {
                        "yesSum": 14,
                        "noSum": 4,
                        "topic": {"id": 45, "name": "Nudity", "category": {"id": 3, "name": "Adult"}, "isSpoiler": False},
                    },
                    {
                        "yesSum": 40,
                        "noSum": 2,
                        "topic": {"id": 12, "name": "Profanity", "category": {"id": 2, "name": "General"}, "isSpoiler": False},
                    },
                    {
                        "yesSum": 0,
                        "noSum": 120,
                        "topic": {"id": 153, "name": "A dog dies", "category": {"id": 1, "name": "Animals"}, "isSpoiler": False},
                    },
                ],
            }
        if dtdd_id == 7770:
            return {
                "item": {"id": 7770, "name": "Arrival Protocol", "imdbId": "tt0000777"},
                "topicItemStats": [
                    {
                        "yesSum": 12,
                        "noSum": 3,
                        "topic": {"id": 45, "name": "Nudity", "category": {"id": 3, "name": "Adult"}, "isSpoiler": False},
                    },
                ],
            }
        if dtdd_id == 8880:
            return {
                "item": {"id": 8880, "name": "Horizon Station", "imdbId": "tt0000888"},
                "topicItemStats": [
                    {
                        "yesSum": 18,
                        "noSum": 4,
                        "topic": {"id": 12, "name": "Profanity", "category": {"id": 2, "name": "General"}, "isSpoiler": False},
                    },
                    {
                        "yesSum": 10,
                        "noSum": 2,
                        "topic": {"id": 22, "name": "Jump scares", "category": {"id": 4, "name": "Horror"}, "isSpoiler": False},
                    },
                ],
            }
        return {"item": {"id": dtdd_id}, "topicItemStats": []}

    return app
