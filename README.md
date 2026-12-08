# EasyWeek API documentation

The current EasyWeek API reference, webhooks and installation guides are on **[developers.easyweek.io](https://developers.easyweek.io)**.

[EasyWeek](https://easyweek.io/business) is online booking and business management software for service businesses: salons, barbershops, clinics, studios, schools and rentals. Developers connect it to their own systems through the API, [webhooks](https://easyweek.io/business/features/webhooks), [Zapier](https://zapier.com/apps/easyweek/integrations), [Make](https://www.make.com/integrations/easyweek) and [n8n](https://github.com/easyweek/n8n-nodes-easyweek).

## OpenAPI file and Postman collection

The EasyWeek Public API v2 (`https://my.easyweek.io/api/public/v2`) as an OpenAPI 3 file and a Postman collection, built from the endpoint pages of developers.easyweek.io:

- [openapi/easyweek-public-api.yaml](openapi/easyweek-public-api.yaml) (also as [JSON](openapi/easyweek-public-api.json)): 47 operations for locations, services, staff, time slots, bookings, customers, goods, POS orders and gift voucher templates
- [postman/EasyWeek-Public-API.postman_collection.json](postman/EasyWeek-Public-API.postman_collection.json): every request with an example body and an example answer, also in the public Postman workspace [EasyWeek Public API](https://www.postman.com/easyweek-api/easyweek-public-api/overview)

To try it, create an API key in your EasyWeek account under Settings, Developers, API keys. In Postman, import the collection and fill the collection variables `apiKey` (the key) and `workspace` (your workspace slug). Every request sends `Authorization: Bearer <key>` and `Workspace: <slug>`.

[EasyWeek-Partner-API.v1.json](EasyWeek-Partner-API.v1.json) is the OpenAPI file of the old Partner API v1 as it was last updated in September 2022, kept for reference.

### Updating the files

```bash
python3 tools/build_openapi.py <path to docusaurus/docs/api-reference/endpoints>
EASYWEEK_API_BASE=<base URL> EASYWEEK_API_KEY=<key> EASYWEEK_WORKSPACE=<slug> python3 tools/check_collection.py
```

`build_openapi.py` rebuilds both files from the documentation pages (needs PyYAML). `check_collection.py` sends every request of the collection to a real workspace, passing ids from one answer to the next, and checks the status codes and the fields of each answer against the documentation. It creates services, customers, bookings, goods and an order, so run it on a test workspace only.

## More for developers

- [Booking widget for developers](https://support.easyweek.io/hc/en-us/articles/19318693889076): every option, method and link format of the booking widget
- [easyweek/widget-example-integration](https://github.com/easyweek/widget-example-integration): add online booking to any website
- [easyweek/booking-widget-react](https://github.com/easyweek/booking-widget-react): React and Next.js
- [easyweek/easyweek-mcp](https://github.com/easyweek/easyweek-mcp): the EasyWeek MCP server for Claude, ChatGPT and Cursor
- [easyweek/n8n-nodes-easyweek](https://github.com/easyweek/n8n-nodes-easyweek): n8n nodes for bookings, clients and free time slots, on [npm](https://www.npmjs.com/package/n8n-nodes-easyweek)
- [easyweek/zapier-easyweek](https://github.com/easyweek/zapier-easyweek): the Zapier integration (triggers on bookings, status changes, sales and reviews; actions for bookings, clients and reviews), on [Zapier](https://zapier.com/apps/easyweek/integrations)
- [easyweek/agent-skills](https://github.com/easyweek/agent-skills): skills for coding agents
