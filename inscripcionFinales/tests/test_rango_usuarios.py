"""
La gestión de usuarios respeta el rango de cada cuenta: solo se gestiona a
quien está por debajo (ver Usuario.roles_que_puede_gestionar y
Usuario.puede_gestionar_a). La cuenta propia se edita como perfil, sin rol.
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from inscripcionFinales.models import Carrera, RegistroAuditoria, Usuario
from inscripcionFinales.tests.test_views import crear_usuario


class Escenario(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.directivo = crear_usuario('dir_rango@test.com', 'Directivo', 'Directiva', 50000001)
        cls.secretario = crear_usuario('sec_rango@test.com', 'Secretario', 'Secretaria', 50000002)
        cls.otro_secretario = crear_usuario('sec2_rango@test.com', 'Secretario', 'Secretario Dos', 50000003)
        cls.preceptor = crear_usuario('prec_rango@test.com', 'Preceptor', 'Preceptora', 50000004)
        cls.alumno = crear_usuario('alu_rango@test.com', 'Estudiante', 'Alumno', 50000005)
        cls.admin = crear_usuario('admin_rango@test.com', 'Estudiante', 'Admin', 50000006, is_superuser=True)


class ReglaTest(Escenario):

    def test_roles_que_puede_gestionar(self):
        todos = {r for r, _ in Usuario.ROL_CHOICES}
        self.assertEqual(self.admin.roles_que_puede_gestionar(), todos)
        self.assertEqual(self.directivo.roles_que_puede_gestionar(), todos)
        self.assertEqual(self.secretario.roles_que_puede_gestionar(), {'Preceptor', 'Profesor', 'Estudiante'})
        self.assertEqual(self.preceptor.roles_que_puede_gestionar(), set())
        self.assertEqual(self.alumno.roles_que_puede_gestionar(), set())

    def test_secretario_solo_gestiona_a_los_de_abajo(self):
        self.assertFalse(self.secretario.puede_gestionar_a(self.directivo))
        self.assertFalse(self.secretario.puede_gestionar_a(self.otro_secretario))
        self.assertTrue(self.secretario.puede_gestionar_a(self.preceptor))
        self.assertTrue(self.secretario.puede_gestionar_a(self.alumno))

    def test_nadie_gestiona_al_superusuario_salvo_otro_superusuario(self):
        self.assertFalse(self.directivo.puede_gestionar_a(self.admin))
        self.assertFalse(self.secretario.puede_gestionar_a(self.admin))
        otro_admin = crear_usuario('admin2_rango@test.com', 'Estudiante', 'Admin Dos', 50000007, is_superuser=True)
        self.assertTrue(otro_admin.puede_gestionar_a(self.admin))

    def test_la_cuenta_propia_no_se_gestiona(self):
        self.assertFalse(self.directivo.puede_gestionar_a(self.directivo))
        self.assertFalse(self.admin.puede_gestionar_a(self.admin))

    def test_el_resto_no_gestiona_a_nadie(self):
        self.assertFalse(self.preceptor.puede_gestionar_a(self.alumno))
        self.assertFalse(self.alumno.puede_gestionar_a(self.preceptor))


class BlanquearTest(Escenario):

    def test_fuera_de_rango_da_403_y_no_cambia_la_contrasena(self):
        self.client.force_login(self.secretario)
        respuesta = self.client.post(f'/blanquear_password/{self.directivo.pk}/')
        self.assertEqual(respuesta.status_code, 403)
        self.directivo.refresh_from_db()
        self.assertTrue(self.directivo.check_password('secreta'))
        self.assertFalse(self.directivo.first_login)

    def test_tampoco_al_superusuario(self):
        self.client.force_login(self.directivo)
        self.assertEqual(self.client.post(f'/blanquear_password/{self.admin.pk}/').status_code, 403)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password('secreta'))

    def test_dentro_del_rango_blanquea(self):
        self.client.force_login(self.secretario)
        respuesta = self.client.post(f'/blanquear_password/{self.alumno.pk}/')
        self.assertEqual(respuesta.status_code, 200)
        self.alumno.refresh_from_db()
        self.assertFalse(self.alumno.check_password('secreta'))


class EditarUsuarioTest(Escenario):

    def datos(self, usuario, **overrides):
        datos = {
            'username': usuario.username, 'nombre_completo': usuario.nombre_completo,
            'email': usuario.email, 'fecha_nac': '', 'dni': usuario.dni, 'direccion': '',
            'localidad': '', 'ciudad': '', 'nacionalidad': '', 'telefono_1': '', 'telefono_2': '',
            'estado_civil': '', 'sexo': '',
        }
        datos.update(overrides)
        return datos

    def test_fuera_de_rango_da_403(self):
        self.client.force_login(self.secretario)
        self.assertEqual(self.client.get(f'/edit_user/{self.directivo.pk}').status_code, 403)
        respuesta = self.client.post(f'/edit_user/{self.directivo.pk}',
                                     self.datos(self.directivo, email='otro@test.com'))
        self.assertEqual(respuesta.status_code, 403)
        self.directivo.refresh_from_db()
        self.assertEqual(self.directivo.email, 'dir_rango@test.com')

    def test_en_el_perfil_propio_no_hay_rol(self):
        self.client.force_login(self.secretario)
        respuesta = self.client.get(f'/edit_user/{self.secretario.pk}')
        self.assertNotIn('rol', respuesta.context['form'].fields)
        self.client.post(f'/edit_user/{self.secretario.pk}', self.datos(self.secretario, rol='Directivo'))
        self.secretario.refresh_from_db()
        self.assertEqual(self.secretario.rol, 'Secretario')

    def test_solo_se_ofrecen_los_roles_del_rango(self):
        self.client.force_login(self.secretario)
        respuesta = self.client.get(f'/edit_user/{self.alumno.pk}')
        roles = {valor for valor, _ in respuesta.context['form'].fields['rol'].choices}
        self.assertEqual(roles, {'Preceptor', 'Profesor', 'Estudiante'})

    def test_un_rol_fuera_del_rango_no_se_guarda(self):
        self.client.force_login(self.secretario)
        self.client.post(f'/edit_user/{self.alumno.pk}', self.datos(self.alumno, rol='Directivo'))
        self.alumno.refresh_from_db()
        self.assertEqual(self.alumno.rol, 'Estudiante')

    def test_dentro_del_rango_cambia_el_rol(self):
        self.client.force_login(self.directivo)
        self.client.post(f'/edit_user/{self.otro_secretario.pk}', self.datos(self.otro_secretario, rol='Preceptor'))
        self.otro_secretario.refresh_from_db()
        self.assertEqual(self.otro_secretario.rol, 'Preceptor')


class BajasYReactivacionTest(Escenario):

    def test_baja_individual_fuera_de_rango(self):
        self.client.force_login(self.secretario)
        self.client.post(f'/delete_user/{self.directivo.pk}')
        self.directivo.refresh_from_db()
        self.assertTrue(self.directivo.is_active)

    def test_baja_multiple_rechaza_las_de_fuera_de_rango(self):
        self.client.force_login(self.secretario)
        respuesta = self.client.post('/eliminar_usuarios_seleccionados/',
                                     {'usuarios_ids': [self.directivo.pk, self.alumno.pk]}, follow=True)
        self.directivo.refresh_from_db()
        self.alumno.refresh_from_db()
        self.assertTrue(self.directivo.is_active)
        self.assertFalse(self.alumno.is_active)
        self.assertContains(respuesta, 'No se dio de baja')

    def test_reactivar_fuera_de_rango_se_rechaza_con_aviso(self):
        Usuario.objects.filter(pk=self.directivo.pk).update(is_active=False)
        self.client.force_login(self.secretario)
        respuesta = self.client.post(f'/reactivar/usuario/{self.directivo.pk}/', follow=True)
        self.assertContains(respuesta, 'No podés gestionar esta cuenta.')
        self.directivo.refresh_from_db()
        self.assertFalse(self.directivo.is_active)

    def test_dados_de_baja_solo_ofrece_reactivar_cuentas_gestionables(self):
        Usuario.objects.filter(pk__in=[self.directivo.pk, self.alumno.pk]).update(is_active=False)
        self.client.force_login(self.secretario)
        respuesta = self.client.get('/dados_de_baja/')
        self.assertContains(respuesta, f'/reactivar/usuario/{self.alumno.pk}/')
        self.assertNotContains(respuesta, f'/reactivar/usuario/{self.directivo.pk}/')

    def test_reactivar_dentro_del_rango(self):
        Usuario.objects.filter(pk=self.alumno.pk).update(is_active=False)
        self.client.force_login(self.secretario)
        self.client.post(f'/reactivar/usuario/{self.alumno.pk}/')
        self.alumno.refresh_from_db()
        self.assertTrue(self.alumno.is_active)


class AltaTest(Escenario):

    def alta(self, rol, dni):
        return self.client.post('/create_user/', {
            'username': f'nuevo{dni}', 'nombre_completo': 'Cuenta Nueva', 'dni': dni, 'rol': rol,
            'nacionalidad': 'Argentina', 'estado_civil': '', 'sexo': '',
        })

    def subir(self, contenido, rol_por_defecto=None):
        datos = {'csv_file': SimpleUploadedFile('usuarios.csv', contenido.encode('utf-8'), content_type='text/csv')}
        if rol_por_defecto:
            datos['rol_por_defecto'] = rol_por_defecto
        return self.client.post('/cargaMasivaEstudiantes/', datos)

    def test_alta_individual_fuera_de_rango_no_se_crea(self):
        self.client.force_login(self.secretario)
        self.alta('Directivo', '60000001')
        self.assertFalse(Usuario.objects.filter(dni='60000001').exists())
        roles = {valor for valor, _ in self.client.get('/create_user/').context['form'].fields['rol'].choices}
        self.assertEqual(roles - {''}, {'Preceptor', 'Profesor', 'Estudiante'})

    def test_alta_individual_dentro_del_rango(self):
        self.client.force_login(self.directivo)
        self.alta('Directivo', '60000002')
        self.assertTrue(Usuario.objects.filter(dni='60000002', rol='Directivo').exists())

    def test_carga_masiva_rechaza_la_fila_fuera_de_rango_y_sigue(self):
        self.client.force_login(self.secretario)
        respuesta = self.subir(
            "Nombre estudiante,Documento estudiante,Rol\n"
            "Jefa Nueva,60000003,Directivo\n"
            "Alumna Nueva,60000004,Estudiante\n"
        )
        self.assertFalse(Usuario.objects.filter(dni='60000003').exists())
        self.assertTrue(Usuario.objects.filter(dni='60000004').exists())
        self.assertContains(respuesta, 'Fila 2:')

    def test_carga_masiva_rol_por_defecto_fuera_de_rango(self):
        self.client.force_login(self.secretario)
        self.subir("Nombre estudiante,Documento estudiante\nJefa Nueva,60000005\n", rol_por_defecto='Directivo')
        self.assertFalse(Usuario.objects.filter(dni='60000005').exists())
        roles = {v for v, _ in self.client.get('/cargaMasivaEstudiantes/').context['formulario']
                 .fields['rol_por_defecto'].choices}
        self.assertEqual(roles, {'Preceptor', 'Profesor', 'Estudiante'})

    def test_carga_masiva_no_toca_cuentas_existentes_fuera_de_rango(self):
        carrera = Carrera.objects.create(nombre_carrera='Profesorado de Historia')
        self.client.force_login(self.directivo)
        respuesta = self.subir(
            "Nombre estudiante,Documento estudiante,Rol,Carrera\n"
            f"Otro Nombre,{self.admin.dni},Estudiante,{carrera.nombre_carrera}\n"
        )
        self.assertContains(respuesta, 'Fila 2:')
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.carrera.exists())
        self.assertEqual((self.admin.nombre_completo, self.admin.rol), ('Admin', 'Estudiante'))

    def test_rol_invalido_lista_solo_los_roles_permitidos(self):
        self.client.force_login(self.secretario)
        respuesta = self.subir("Nombre estudiante,Documento estudiante,Rol\nX,60000007,Rector\n")
        self.assertContains(respuesta, 'Opciones: Preceptor, Profesor, Estudiante')

    def test_carga_masiva_dentro_del_rango(self):
        self.client.force_login(self.directivo)
        self.subir("Nombre estudiante,Documento estudiante,Rol\nJefa Nueva,60000006,Directivo\n")
        self.assertTrue(Usuario.objects.filter(dni='60000006', rol='Directivo').exists())


class ListaUsuariosTest(Escenario):

    def test_marca_que_cuentas_se_pueden_gestionar(self):
        self.client.force_login(self.secretario)
        filas = {f['id']: f['gestionable'] for f in self.client.get('/api/usuarios/').json()['results']}
        self.assertFalse(filas[self.directivo.pk])
        self.assertFalse(filas[self.secretario.pk])
        self.assertTrue(filas[self.alumno.pk])


class AuditoriaDeEdicionTest(Escenario):
    """Cada edición de una cuenta queda en la auditoría, con lo que cambió."""

    datos = EditarUsuarioTest.datos

    def test_cambio_de_rol_queda_auditado(self):
        self.client.force_login(self.directivo)
        self.client.post(f'/edit_user/{self.alumno.pk}', self.datos(self.alumno, rol='Preceptor'))
        registro = RegistroAuditoria.objects.get(modelo_afectado='Usuario', objeto_id=str(self.alumno.pk))
        self.assertEqual(registro.accion, 'Editó la cuenta de Alumno')
        self.assertEqual((registro.valor_anterior, registro.valor_nuevo), ('rol: Estudiante', 'rol: Preceptor'))
        self.assertEqual(registro.usuario, self.directivo)

    def test_cambio_de_email_en_el_perfil_propio_queda_auditado(self):
        self.client.force_login(self.alumno)
        self.client.post(f'/edit_user/{self.alumno.pk}', self.datos(self.alumno, email='nuevo@test.com'))
        registro = RegistroAuditoria.objects.get(modelo_afectado='Usuario', objeto_id=str(self.alumno.pk))
        self.assertEqual((registro.valor_anterior, registro.valor_nuevo),
                         ('email: alu_rango@test.com', 'email: nuevo@test.com'))

    def test_sin_cambios_en_esos_campos_no_registra(self):
        self.client.force_login(self.directivo)
        self.client.post(f'/edit_user/{self.alumno.pk}', self.datos(self.alumno, rol='Estudiante', ciudad='Lanús'))
        self.alumno.refresh_from_db()
        self.assertEqual(self.alumno.ciudad, 'Lanús')
        self.assertFalse(RegistroAuditoria.objects.filter(modelo_afectado='Usuario').exists())

    def test_email_vacio_sin_cambios_no_registra(self):
        Usuario.objects.filter(pk=self.alumno.pk).update(email='')
        self.alumno.refresh_from_db()
        self.client.force_login(self.directivo)
        self.client.post(f'/edit_user/{self.alumno.pk}', self.datos(self.alumno, rol='Estudiante', email=''))
        self.assertFalse(RegistroAuditoria.objects.filter(modelo_afectado='Usuario').exists())
