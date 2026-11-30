// Runs on the Maestro host against the isolated fixture application only.
// Request the outcome only after the device flow has submitted its pending test batch.
var response = http.post('http://127.0.0.1:18000/_fixtures/resolve-pending');
if (response.status !== 200) throw new Error('Could not resolve the native test fixture');
