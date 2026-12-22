cmake_minimum_required(VERSION 3.24)
project(streetkit VERSION 0.1.0 LANGUAGES CXX)

# The C++ half of streetkit: reading tiles and the manifest, choosing what to stream, walking, riding and flying,
# and the views over a map (signs, places, night lights, a bike's handlebars). A game fetches this repository and
# links `streetkit`; the headers that draw (tile_stream.h and the *_view.h) also need the game's Strata target,
# strata::static, which streetkit does not fetch itself so that a game pins one Strata for everything.
#
# include/streetkit/app/ (namespace streetkit::app) is the layer a game's app shell is built from: scripted input, the
# controller, text size, saved view settings, the tile reader thread and the load pacer. A game adds a window, its own
# screens and a short main().

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(streetkit STATIC src/tile.cpp src/zstd_frame.cpp)
add_library(streetkit::streetkit ALIAS streetkit)
target_include_directories(streetkit PUBLIC include include/streetkit)
if(NOT MSVC)
  target_compile_options(streetkit PRIVATE -Wall -Wextra)
endif()

# zstd: format v2 tiles can be stored as whole-file zstd frames. It is plain C and builds under Emscripten too, so the
# browser reads the same files. A game that only has uncompressed sets can turn it off.
option(STREETKIT_WITH_ZSTD "Read zstd-compressed tile files (fetches zstd)" ON)
if(STREETKIT_WITH_ZSTD)
  include(FetchContent)
  set(ZSTD_BUILD_PROGRAMS OFF CACHE BOOL "" FORCE)
  set(ZSTD_BUILD_TESTS OFF CACHE BOOL "" FORCE)
  set(ZSTD_BUILD_CONTRIB OFF CACHE BOOL "" FORCE)
  set(ZSTD_BUILD_SHARED OFF CACHE BOOL "" FORCE)
  set(ZSTD_BUILD_STATIC ON CACHE BOOL "" FORCE)
  set(ZSTD_LEGACY_SUPPORT OFF CACHE BOOL "" FORCE)   # only the current frame format is ever written
  set(ZSTD_MULTITHREAD_SUPPORT OFF CACHE BOOL "" FORCE)   # one thread in the browser, and a tile is small
  FetchContent_Declare(zstd
    GIT_REPOSITORY https://github.com/facebook/zstd.git
    GIT_TAG 794ea1b0afca0f020f4e57b6732332231fb23c70   # v1.5.6
    SOURCE_SUBDIR build/cmake)
  FetchContent_MakeAvailable(zstd)
  target_link_libraries(streetkit PRIVATE libzstd_static)
  target_compile_definitions(streetkit PRIVATE STREETKIT_WITH_ZSTD)
endif()

if(EMSCRIPTEN)
  target_link_options(streetkit INTERFACE -sFETCH)   # emscripten_fetch_transport.h
  if(PROJECT_IS_TOP_LEVEL)   # CI: the library, the fetch transport and zstd build for the browser; run with node
    add_executable(web_smoke tests/web/web_smoke.cpp)
    target_link_libraries(web_smoke PRIVATE streetkit)
    target_link_options(web_smoke PRIVATE -sNODERAWFS=1 -sALLOW_MEMORY_GROWTH=1)
  endif()
endif()

option(STREETKIT_BUILD_TESTS "Build streetkit's unit tests" ${PROJECT_IS_TOP_LEVEL})
if(STREETKIT_BUILD_TESTS AND NOT EMSCRIPTEN)
  enable_testing()
  add_executable(test_streetkit tests/cpp/test_streetkit.cpp)
  target_link_libraries(test_streetkit PRIVATE streetkit)
  if(NOT MSVC)
    target_compile_options(test_streetkit PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME units COMMAND test_streetkit ${CMAKE_CURRENT_BINARY_DIR}/fixture)
  add_executable(test_transit tests/cpp/test_transit.cpp)
  target_link_libraries(test_transit PRIVATE streetkit)
  add_test(NAME transit COMMAND test_transit)
  add_executable(test_weather tests/cpp/test_weather.cpp)
  target_link_libraries(test_weather PRIVATE streetkit)
  if(NOT MSVC)
    target_compile_options(test_weather PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME weather COMMAND test_weather)
  add_executable(test_lod tests/cpp/test_lod.cpp)
  target_link_libraries(test_lod PRIVATE streetkit)
  add_test(NAME lod COMMAND test_lod)
  add_executable(test_tiles_v2 tests/cpp/test_tiles_v2.cpp)
  target_link_libraries(test_tiles_v2 PRIVATE streetkit)
  add_test(NAME tiles_v2 COMMAND test_tiles_v2 ${CMAKE_CURRENT_BINARY_DIR}/fixture_v2 ${CMAKE_CURRENT_BINARY_DIR}/fixture_v2z)
  add_executable(test_http_tile_source tests/cpp/test_http_tile_source.cpp)
  target_link_libraries(test_http_tile_source PRIVATE streetkit)
  add_test(NAME http_tile_source COMMAND test_http_tile_source)
  add_executable(lod_view tools/lod_view.cpp)
  target_link_libraries(lod_view PRIVATE streetkit)

  # The app layer (include/streetkit/app): what the games built on streetkit share around the library.
  add_executable(test_app tests/cpp/test_app.cpp)
  target_link_libraries(test_app PRIVATE streetkit)
  if(NOT MSVC)
    target_compile_options(test_app PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME app COMMAND test_app)
endif()

# Stream (tile_stream.h) draws, so its tests need Strata and a headless surface: Strata is fetched here, pinned in
# tests/strata.ref, only to build them. On a machine with no GL the test skips itself (exit 77).
option(STREETKIT_BUILD_STREAM_TESTS "Build the Stream tests, which fetch Strata" ${STREETKIT_BUILD_TESTS})
if(STREETKIT_BUILD_STREAM_TESTS AND STREETKIT_BUILD_TESTS AND NOT EMSCRIPTEN)
  include(FetchContent)
  file(READ "${CMAKE_CURRENT_SOURCE_DIR}/tests/strata.ref" _strata_ref)
  string(STRIP "${_strata_ref}" _strata_ref)
  set(STRATA_BUILD_TESTS OFF CACHE BOOL "" FORCE)
  set(STRATA_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
  set(STRATA_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
  set(STRATA_WITH_USD OFF CACHE BOOL "" FORCE)
  set(STRATA_WITH_SDL OFF CACHE BOOL "" FORCE)   # headless only: no window, no SDL
  FetchContent_Declare(strata
    GIT_REPOSITORY https://github.com/Preponderous-Software/strata.git
    GIT_TAG ${_strata_ref})
  FetchContent_MakeAvailable(strata)
  add_executable(test_stream tests/cpp/test_stream.cpp)
  target_link_libraries(test_stream PRIVATE streetkit strata::static)
  if(NOT MSVC)
    target_compile_options(test_stream PRIVATE -Wall -Wextra)
  endif()
  add_executable(test_holiday tests/cpp/test_holiday.cpp)   # no GL: Strata is linked for its vertex types
  target_link_libraries(test_holiday PRIVATE streetkit strata::static)
  if(NOT MSVC)
    target_compile_options(test_holiday PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME holiday COMMAND test_holiday)
  find_package(Threads REQUIRED)  # the app layer's tile reader
  add_executable(test_tile_reader tests/cpp/test_tile_reader.cpp)
  target_link_libraries(test_tile_reader PRIVATE streetkit strata::static Threads::Threads)
  if(NOT MSVC)
    target_compile_options(test_tile_reader PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME tile_reader COMMAND test_tile_reader ${CMAKE_CURRENT_BINARY_DIR}/fixture)
  add_executable(test_stream_v2 tests/cpp/test_stream_v2.cpp)
  target_include_directories(test_stream_v2 PRIVATE tests/cpp)
  target_link_libraries(test_stream_v2 PRIVATE streetkit strata::static)
  if(NOT MSVC)
    target_compile_options(test_stream_v2 PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME stream_v2 COMMAND test_stream_v2 ${CMAKE_CURRENT_BINARY_DIR}/fixture_v2z)
  set_tests_properties(stream_v2 PROPERTIES SKIP_RETURN_CODE 77
    ENVIRONMENT "LIBGL_ALWAYS_SOFTWARE=1;GALLIUM_DRIVER=llvmpipe")
  add_executable(test_transit_view tests/cpp/test_transit_view.cpp)
  target_link_libraries(test_transit_view PRIVATE streetkit strata::static)
  if(NOT MSVC)
    target_compile_options(test_transit_view PRIVATE -Wall -Wextra)
  endif()
  add_test(NAME transit_view COMMAND test_transit_view)
  set_tests_properties(transit_view PROPERTIES SKIP_RETURN_CODE 77
    ENVIRONMENT "LIBGL_ALWAYS_SOFTWARE=1;GALLIUM_DRIVER=llvmpipe")
  add_executable(test_eras tests/cpp/test_eras.cpp)   # the change columns are Strata render items
  target_link_libraries(test_eras PRIVATE streetkit strata::static)
  add_test(NAME eras COMMAND test_eras ${CMAKE_CURRENT_BINARY_DIR}/fixture_eras_v2)
  add_test(NAME stream_v2_eras COMMAND test_stream_v2 ${CMAKE_CURRENT_BINARY_DIR}/fixture_eras_v2 100)
  set_tests_properties(stream_v2_eras PROPERTIES SKIP_RETURN_CODE 77
    ENVIRONMENT "LIBGL_ALWAYS_SOFTWARE=1;GALLIUM_DRIVER=llvmpipe")
  add_test(NAME stream COMMAND test_stream)
  set_tests_properties(stream PROPERTIES SKIP_RETURN_CODE 77
    ENVIRONMENT "LIBGL_ALWAYS_SOFTWARE=1;GALLIUM_DRIVER=llvmpipe")
endif()
