# Connect Talk2Database to ChatGPT over MCP

The optional Streamable HTTP endpoint at `/api/mcp` exposes one registered connection. ChatGPT can use `list_tables`, `describe_table`, and `query_database` to answer questions. Queries use Talk2Database's existing SQL guard, read-only transactions, and timeouts. Query results are returned to ChatGPT, with a default of 25 rows, a maximum of 100 rows, and a response size limit. ChatGPT generates SQL from the tool results, so the MCP tools do not require a separate AI provider call from Talk2Database.

## Set up the connection

1. In Talk2Database, register the database with a database account that has read access only to the tables or views you want to share with ChatGPT. Create an active non-admin panel user and grant that user access to the connection. Get the IDs from the panel's authenticated `GET /api/users` (admin) and `GET /api/connections` endpoints. The database user's grants determine which data SQL can access. The panel's schema browsing filters only affect discovery.
2. Serve Talk2Database on a public HTTPS hostname reachable by ChatGPT. If you use a reverse proxy, preserve the public `Host`, `Authorization`, and MCP headers. Forward both `/api/mcp` and `/.well-known/oauth-protected-resource/api/mcp` to the panel.
3. Configure an OAuth 2.1 authorization server for the MCP resource URL, such as `https://panel.example.com/api/mcp`. It must publish discovery metadata, support authorization code with PKCE S256 and the ChatGPT callback, and issue RS256 JWT **access tokens**. Configure the token audience to the exact MCP URL and include the configured scope in the space-separated `scope` claim. Select an OAuth user and record the `sub` claim issued in their access token. Use CIMD, dynamic client registration, or a predefined client, according to what your provider supports. For callback and discovery requirements, see [OpenAI's MCP authentication guide](https://developers.openai.com/apps-sdk/build/auth/).
4. Set these values in `.env` and run `docker compose up -d --build`.

   ```dotenv
   MCP_ENABLED=true
   MCP_PUBLIC_URL=https://panel.example.com/api/mcp
   MCP_OAUTH_ISSUER=https://auth.example.com/
   MCP_OAUTH_JWKS_URL=https://auth.example.com/.well-known/jwks.json
   MCP_OAUTH_SUBJECT=your-authorization-server-subject
   MCP_OAUTH_SCOPE=mcp:read
   MCP_USER_ID=7
   MCP_CONNECTION_ID=12
   ```

   Use the issuer and JWKS URL published by your provider. The issuer must exactly match the JWT's `iss` claim, including any trailing slash. The subject maps to the configured Talk2Database user. Keep MCP disabled when the connection is no longer needed, or revoke the user's connection access in the panel.
5. In ChatGPT, enable developer mode in **Settings → Apps → Advanced settings**, then create an app with the public MCP URL and choose **OAuth**. Sign in with the OAuth user you configured. Add the app to a conversation and ask it to list the available tables. See [Connect from ChatGPT](https://developers.openai.com/apps-sdk/deploy/connect-chatgpt/).
