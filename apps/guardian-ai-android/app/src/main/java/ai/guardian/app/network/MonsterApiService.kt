package ai.guardian.app.network

import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.GET

/** Tunnel client for the home Monster AI instance. Call Guard routes are not part of this app. */
interface MonsterApiService {
    @GET("health")
    suspend fun health(): Response<ResponseBody>

    @GET("api/guardian/status")
    suspend fun guardianStatus(): Response<ResponseBody>

    @GET("api/guardian/connection")
    suspend fun guardianConnection(): Response<ResponseBody>
}
