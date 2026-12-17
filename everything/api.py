"""Searches through the optional Everything HTTP API server."""
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from .settings import SETTINGS, logger

# Windows retries a refused local connection for 2 s per address. A running server
# accepts within milliseconds.
PROBE_SECONDS = 0.3

def api_listening(endpoint: str) -> bool:
    """Whether anything accepts connections at `endpoint`, answered quickly."""
    url = urllib.parse.urlsplit(endpoint)
    port = url.port or (443 if url.scheme == 'https' else 80)
    try:
        socket.create_connection((url.hostname, port), PROBE_SECONDS).close()
    except OSError:
        return False
    return True

def search_everything_api(query):
    """
    Search Everything using the HTTP API

    Args:
        query: The search query

    Returns:
        A tuple of (count, results) where results is a list of dictionaries
        with keys: filename, path, size, date_modified

    Raises:
        Exception: If the API request fails
    """
    try:
        # Log the original query
        logger.info(f"API search - Original query: '{query}'")

        # Encode the query for URL
        encoded_query = urllib.parse.quote(query)

        # Make the request
        url = f"{SETTINGS['api_endpoint']}?q={encoded_query}"
        logger.info(f"Making API request to: {url}")

        with urllib.request.urlopen(url, timeout=5) as response:
            # Log response status
            logger.info(f"API response status: {response.status}")

            # Parse the JSON response
            response_data = response.read()
            logger.debug("Raw response prefix: %s", response_data[:200])

            data = json.loads(response_data.decode('utf-8'))

            # Log result count
            count = data.get('count', 0)
            logger.info(f"API returned {count} results")

            # Return the count and results
            return count, data.get('results', [])
    except urllib.error.HTTPError as e:
        logger.error(f"HTTP Error: {e.code} - {e.reason}")
        if e.code == 400:
            raise Exception(
                f"Bad request to Everything API: The query '{query}' is invalid"
            )
        elif e.code == 404:
            raise Exception("Everything API endpoint not found. Check the API URL")
        else:
            raise Exception(f"HTTP Error {e.code} from Everything API: {e.reason}")
    except urllib.error.URLError as e:
        logger.error(f"URL Error: {str(e)}")
        raise Exception(
            f"Error connecting to Everything API: {e}\n"
            "Make sure the API server is running"
        )
    except json.JSONDecodeError as e:
        logger.error(f"JSON Decode Error: {str(e)}")
        raise Exception(
            "Error parsing response from Everything API. The response is not valid JSON"
        )
    except Exception as e:
        logger.error(
            f"Unexpected error in search_everything_api: {str(e)}", exc_info=True
        )
        raise Exception(f"Error searching Everything API: {str(e)}")
