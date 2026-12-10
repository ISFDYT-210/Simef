import secrets
import string
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone
from .choices import ESTADO_CIVIL_CHOICES, SEXO_CHOICES, MODALIDAD_CHOICES

validador_telefono = RegexValidator(
    r'^\d{10}$',
    'El teléfono debe tener exactamente 10 dígitos (código de área + número, sin espacios ni guiones). Ej: 2211234567'
)

validador_dni = RegexValidator(r'^[0-9]+$', 'El DNI solo puede tener números.')

# Alfabeto sin caracteres ambiguos (0/O, 1/l/I) para que una contraseña
# generada se pueda transcribir a mano sin errores.
_ALFABETO_PASSWORD = string.ascii_uppercase.replace('O', '').replace('I', '') + \
    string.ascii_lowercase.replace('l', '') + \
    string.digits.replace('0', '').replace('1', '')


def generar_password_aleatoria(longitud=10):
    """
    Contraseña aleatoria para un usuario nuevo o para blanquear una cuenta.
    Cada cuenta recibe una distinta (antes todas usaban la misma, PASSWORD_PREDETERMINADA
    = '12345678', un blanco fácil de adivinar). Se muestra una sola vez a quien
    da de alta/blanquea la cuenta; después queda solo el hash, como cualquier otra.
    """
    return ''.join(secrets.choice(_ALFABETO_PASSWORD) for _ in range(longitud))


# === Matriz de capacidades por rol ===========================================
# Única fuente de verdad del "alcance" de cada rol. Para cambiar qué puede
# hacer un rol, se edita SOLO este diccionario.
CAPACIDADES_POR_ROL = {
    'Directivo':  {'gestionar_usuarios', 'gestionar_materias', 'ver_materias',
                   'gestionar_mesas', 'abrir_inscripciones', 'ver_reportes', 'ver_auditoria'},
    'Secretario': {'gestionar_usuarios', 'gestionar_materias', 'ver_materias',
                   'gestionar_mesas', 'abrir_inscripciones', 'ver_reportes'},
    'Preceptor':  {'ver_materias', 'gestionar_mesas', 'abrir_inscripciones',
                   'cargar_notas', 'ver_reportes'},
    'Profesor':   {'cargar_notas', 'ver_reportes'},
    'Estudiante': {'inscribirse'},
}

# Qué cuentas gestiona cada rol (editar, blanquear, dar de alta o de baja):
# El Directivo, todas; el Secretario, las de abajo; el resto, ninguna.
ROLES_QUE_GESTIONA = {
    'Directivo':  {'Directivo', 'Secretario', 'Preceptor', 'Profesor', 'Estudiante'},
    'Secretario': {'Preceptor', 'Profesor', 'Estudiante'},
}


class UsuarioManager(BaseUserManager):

    def create_user(self, dni, password=None, hasher='default', **extra_fields):
        """hasher: el de la carga masiva pasa el provisorio, que es más rápido (#291)."""
        if not dni:
            raise ValueError('Los usuarios deben tener un DNI')
        email = extra_fields.get('email')
        if email:
            extra_fields['email'] = self.normalize_email(email)
        user = self.model(dni=dni, **extra_fields)
        user.password = make_password(password, hasher=hasher)
        user.save(using=self._db)
        return user

    def create_superuser(self, dni, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_admin', True)
        return self.create_user(dni, password, **extra_fields)


class Usuario(AbstractBaseUser, PermissionsMixin):

    # Opcional: a diferencia del dni, no es el identificador de login. null=True
    # (y no solo blank=True) para que varias cuentas sin email no choquen contra
    # el unique (Postgres permite múltiples NULL en una columna unique; con
    # cadenas vacías '' violaría la restricción).
    email = models.EmailField('email', max_length=254, unique=True, null=True, blank=True)
    username = models.CharField('username', unique=True, null=True, max_length=100, blank=False)
    nombre_completo = models.CharField('nombre_completo', max_length=200, null=True, blank=True)
    fecha_nac = models.DateField('fecha_nac', null=True, blank=True)
    # Identificador de login (ver USERNAME_FIELD). Obligatorio y, por convención
    # de los formularios de edición (no a nivel de base), no se puede modificar
    # una vez creada la cuenta.
    dni = models.CharField('dni', max_length=15, unique=True, validators=[validador_dni])
    direccion = models.CharField('direccion', max_length=50, null=True, blank=True)
    localidad = models.CharField('localidad', max_length=50, null=True, blank=True)
    ciudad = models.CharField('ciudad', max_length=100, null=True, blank=True)
    nacionalidad = models.CharField('nacionalidad', max_length=50, null=True, blank=True)
    telefono_1 = models.CharField('telefono_1', max_length=10, null=True, blank=True, validators=[validador_telefono])
    telefono_2 = models.CharField('telefono_2', max_length=10, null=True, blank=True, validators=[validador_telefono])
    estado_civil = models.CharField('estado_civil', choices=ESTADO_CIVIL_CHOICES, max_length=50, null=True, blank=True)
    sexo = models.CharField('sexo', choices=SEXO_CHOICES, max_length=10, null=True, blank=True)
    imagen = models.ImageField('imagenPerfil', upload_to='perfil/', max_length=200, null=True, blank=True)
    is_admin = models.BooleanField('is_admin', default=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    carrera = models.ManyToManyField('Carrera', blank=True)
    first_login = models.BooleanField(default=True, help_text="True si es el primer login del usuario")

    # Bloqueo progresivo de login (ver duracion_bloqueo_login más abajo): cada
    # vez que esta cuenta se bloquea de nuevo por intentos fallidos, el
    # bloqueo siguiente dura más. Se resetea al iniciar sesión con éxito.
    nivel_bloqueo_login = models.PositiveIntegerField(default=0)
    bloqueado_login_hasta = models.DateTimeField(null=True, blank=True)

    # === Roles ===============================================================
    DIRECTIVO = 'Directivo'
    SECRETARIO = 'Secretario'
    PRECEPTOR = 'Preceptor'
    PROFESOR = 'Profesor'
    ESTUDIANTE = 'Estudiante'

    ROL_CHOICES = (
        (DIRECTIVO, 'Director/a'),
        (SECRETARIO, 'Secretario/a'),
        (PRECEPTOR, 'Preceptor/a'),
        (PROFESOR, 'Profesor/a'),
        (ESTUDIANTE, 'Estudiante'),
    )
    rol = models.CharField(max_length=20, choices=ROL_CHOICES, default=ESTUDIANTE)

    objects = UsuarioManager()

    USERNAME_FIELD = 'dni'
    REQUIRED_FIELDS = []

    def __str__(self):
        return self.nombre_completo or self.dni

    # === Identidad por rol ===================================================
    def es_estudiante(self):
        return self.rol == self.ESTUDIANTE

    def es_profesor(self):
        return self.rol == self.PROFESOR

    def es_directivo(self):
        return self.rol == self.DIRECTIVO

    def es_secretario(self):
        return self.rol == self.SECRETARIO

    def es_preceptor(self):
        return self.rol == self.PRECEPTOR

    def es_super_admin(self):
        return self.is_superuser

    # === Alcance: capacidades ===============================================
    def tiene_capacidad(self, capacidad):
        """El super admin puede todo; el resto, según la matriz de su rol."""
        if self.is_superuser:
            return True
        return capacidad in CAPACIDADES_POR_ROL.get(self.rol, set())

    def puede_gestionar_usuarios(self):
        return self.tiene_capacidad('gestionar_usuarios')

    def roles_que_puede_gestionar(self):
        if self.is_superuser:
            return {rol for rol, _ in self.ROL_CHOICES}
        return set(ROLES_QUE_GESTIONA.get(self.rol, set()))

    def puede_gestionar_a(self, otro):
        """La cuenta propia no: se edita como perfil, sin rol."""
        if otro.pk == self.pk or (otro.is_superuser and not self.is_superuser):
            return False
        return otro.rol in self.roles_que_puede_gestionar()

    def puede_gestionar_materias(self):
        return self.tiene_capacidad('gestionar_materias')

    def puede_ver_materias(self):
        return self.tiene_capacidad('ver_materias')

    def puede_gestionar_mesas(self):
        return self.tiene_capacidad('gestionar_mesas')

    def puede_abrir_inscripciones(self):
        return self.tiene_capacidad('abrir_inscripciones')

    def puede_cargar_notas(self):
        return self.tiene_capacidad('cargar_notas')

    def puede_ver_reportes(self):
        return self.tiene_capacidad('ver_reportes')

    def puede_ver_auditoria(self):
        return self.tiene_capacidad('ver_auditoria')

    def puede_ver_dados_de_baja(self):
        """Ve la pantalla "Dados de baja" quien puede dar de baja algo (#270)."""
        return any(self.tiene_capacidad(c) for c in ('gestionar_usuarios', 'gestionar_materias', 'gestionar_mesas'))

    def puede_administrar(self):
        """Atajo: ¿es personal administrativo (no estudiante ni profesor)?"""
        return self.is_superuser or self.rol in (self.DIRECTIVO, self.SECRETARIO, self.PRECEPTOR)

    # === Consultas por rol ===================================================
    def puede_cargar_notas_de(self, materia):
        """True si puede cargar notas de ESTA materia en particular."""
        if not self.tiene_capacidad('cargar_notas'):
            return False
        # El super admin siempre puede; el preceptor gestiona todas las materias
        if self.is_superuser or self.es_preceptor():
            return True
        # El profesor, solo las materias que dicta
        if self.es_profesor():
            return materia.profesor_id == self.id
        return False

    def puede_ver_acta_de(self, mesa):
        """True si puede ver el acta volante de ESTA mesa de final."""
        if self.is_superuser or self.tiene_capacidad('gestionar_mesas'):
            return True
        # El profesor, solo las mesas de las materias que dicta
        if self.es_profesor():
            return mesa.materia.profesor_id == self.id
        return False

    def puede_ver_reporte_de(self, estudiante):
        """True si puede ver el reporte/constancia de ESTE estudiante."""
        if self.is_superuser:
            return True
        # Cada usuario puede ver su propio reporte
        if self.id == estudiante.id:
            return True
        if not self.tiene_capacidad('ver_reportes'):
            return False
        # Personal administrativo: cualquier estudiante
        if self.rol in (self.DIRECTIVO, self.SECRETARIO, self.PRECEPTOR):
            return True
        # Profesor: solo estudiantes inscriptos en sus materias
        if self.es_profesor():
            return usuarios_materia.objects.filter(
                usuario=estudiante, materia__profesor=self
            ).exists()
        return False

    # Para elegir a quién asignar algo: solo cuentas de alta. Un usuario dado
    # de baja (is_active=False, #270) conserva su historial pero no se ofrece.
    @classmethod
    def obtener_profesores(cls):
        return cls.objects.filter(rol=cls.PROFESOR, is_active=True).order_by('nombre_completo')

    @classmethod
    def obtener_estudiantes(cls):
        return cls.objects.filter(rol=cls.ESTUDIANTE, is_active=True).order_by('nombre_completo')

    @classmethod
    def obtener_por_rol(cls, rol):
        return cls.objects.filter(rol=rol, is_active=True).order_by('nombre_completo')


# Minutos que dura el primer bloqueo de login y cuánto suma cada bloqueo
# siguiente de la misma cuenta (ver duracion_bloqueo_login).
BLOQUEO_LOGIN_MINUTOS_BASE = 10
BLOQUEO_LOGIN_MINUTOS_TOPE = 120


def duracion_bloqueo_login(request):
    """
    AXES_COOLOFF_TIME como función: 10 minutos la primera vez que una cuenta
    se bloquea por intentos fallidos; cada bloqueo siguiente de la MISMA
    cuenta suma otros 10 (10, 20, 30, ...) hasta un tope, en vez de siempre
    la misma duración fija. Se resetea con un login exitoso (ver
    CustomLoginView.form_valid).

    django-axes llama a esta función en dos momentos distintos por cada
    intento fallido: para decidir hasta cuándo bloquear (antes de saber si
    ESTE intento en particular cruza el límite) y para mostrar el tiempo
    restante en la pantalla de bloqueo. Por eso no se puede "incrementar el
    nivel" acá sin más: si la cuenta ya tiene un bloqueo vigente
    (bloqueado_login_hasta en el futuro), es el MISMO episodio y se devuelve
    la duración ya fijada; recién cuando no hay uno vigente se arranca un
    episodio nuevo y ahí sí sube de nivel.
    """
    dni = (request.POST.get('username') or '').strip() if request else ''
    duracion_default = timedelta(minutes=BLOQUEO_LOGIN_MINUTOS_BASE)
    if not dni:
        return duracion_default

    usuario = Usuario.objects.filter(dni=dni).first()
    if not usuario:
        return duracion_default

    ahora = timezone.now()
    if usuario.bloqueado_login_hasta and usuario.bloqueado_login_hasta > ahora:
        return usuario.bloqueado_login_hasta - ahora

    nivel = usuario.nivel_bloqueo_login + 1
    minutos = min(BLOQUEO_LOGIN_MINUTOS_BASE * nivel, BLOQUEO_LOGIN_MINUTOS_TOPE)
    duracion = timedelta(minutes=minutos)
    usuario.nivel_bloqueo_login = nivel
    usuario.bloqueado_login_hasta = ahora + duracion
    usuario.save(update_fields=['nivel_bloqueo_login', 'bloqueado_login_hasta'])
    return duracion


# === Baja lógica (#270) ======================================================
# Las materias, las mesas de final y las inscripciones a final no se borran:
# se dan de baja (activo=False). Dejan de aparecer en los listados y en lo que
# se ofrece para inscribirse, y sus cursadas, notas y actas quedan intactas. Los
# usuarios se dan de baja con is_active=False, que además les impide entrar.
# Ver inscripcionFinales/bajas.py.
#
# Además, ninguna relación que lleve a resultados académicos borra en cascada:
# son on_delete=PROTECT, así que ni el admin ni la consola pueden borrar una
# materia, una mesa o un usuario que tenga cursadas, inscripciones o actas.

class BajaLogicaQuerySet(models.QuerySet):
    def de_alta(self):
        return self.filter(activo=True)

    def de_baja(self):
        return self.filter(activo=False)


def campo_de_alta():
    # db_default: la columna queda con DEFAULT true en la base, así una versión
    # anterior de la app (que no conoce el campo) puede seguir dando de alta
    # filas mientras se publica la nueva.
    return models.BooleanField('De alta', default=True, db_default=True)


class Carrera(models.Model):
    nombre_carrera = models.CharField('nombre_carrera',unique = True, max_length=100)
    num_resolucion = models.CharField('num_resolucion', max_length=100, blank = True, null = True)
    duracion_carrera = models.PositiveBigIntegerField(default=3)
    instituto = models.ForeignKey('Instituto', on_delete=models.PROTECT, null=True)
    
    def __str__(self):
        return self.nombre_carrera
    
    

class usuarios_carreras(models.Model):
    carreras = models.ManyToManyField('Carrera', blank=False)
    usuario= models.ManyToManyField('Usuario', blank=False)
    
class materia_carrera(models.Model):
    materia = models.ForeignKey('Materia', on_delete=models.CASCADE, null=True)
    carrera = models.ForeignKey('Carrera', on_delete=models.CASCADE, null=True)

class Instituto(models.Model):
    nombre_instituto = models.CharField('nombre_instituto',unique = True, max_length=100)
    email_instituto = models.EmailField('email_instituto', max_length=254, unique = True)
    direccion=models.CharField('direccion', max_length=50)
    localidad=models.CharField('localidad', max_length=50)
    ciudad=models.CharField('ciudad', max_length=100)
    telefono_1 = models.CharField('telefono_1', max_length=15, null=True, blank=True)
    telefono_2 = models.CharField('telefono_2', max_length=15, null=True, blank=True)
    
    imagen = models.ImageField('imagenPerfil', upload_to='perfil/', max_length=200,blank = True,null = True)
    
    def __str__(self):
        return self.nombre_instituto


class Materia(models.Model):
    nombre_materia = models.CharField('nombre_materia', max_length=200)
    carrera = models.ForeignKey('Carrera', on_delete=models.PROTECT, null=True)
    profesor = models.ForeignKey('Usuario', on_delete=models.PROTECT, null=True)
    inscripcionAbierta = models.BooleanField(default=False)
    activo = campo_de_alta()

    objects = BajaLogicaQuerySet.as_manager()

    Inicio = '12:00'
    Inicio1 = '14:00'
    Inicio2 = '16:00'
    Inicio3 = '18:00'
    Inicio4 = '20:00'
    
    HORARIO_CHOICES = ( 
        
        ('12:00', '12:00'),
        ('14:00', '14:00'),
        ('16:00', '16:00'),
        ('18:00', '18:00'),
        ('20:00', '20:00')
        )
   
    Horario=models.CharField(max_length=22, choices=HORARIO_CHOICES, default='12:00')   
       
    ANIO_CHOICES = (
             
        (1, '1'),
        (2, '2'),
        (3, '3'), 
        (4, '4'),       
     )
    anio=models.IntegerField(choices=ANIO_CHOICES, default=1)

    DIA_CHOICES = (
        ('Lunes', 'Lunes'),
        ('Martes', 'Martes'),
        ('Miércoles', 'Miércoles'),
        ('Jueves', 'Jueves'),
        ('Viernes', 'Viernes'),
    )
    dia = models.CharField(max_length=20, choices=DIA_CHOICES, default='Lunes')

    class Meta:
        # Red de seguridad en la base; acentos y espacios los controla clean().
        constraints = [models.UniqueConstraint(Lower(Trim('nombre_materia')), 'carrera', 'anio',
                                               name='materia_unica_por_carrera_y_anio')]

    def __str__(self):
        return self.nombre_materia

    def repetida(self):
        """Otra materia (de alta o de baja) con el mismo nombre en la misma carrera y año."""
        from .carga_masiva import clave  # carga_masiva importa este módulo
        otras = Materia.objects.filter(carrera_id=self.carrera_id, anio=self.anio).exclude(pk=self.pk)
        return next((m for m in otras if clave(m.nombre_materia) == clave(self.nombre_materia)), None)

    def clean(self):
        otra = self.repetida()
        if otra:
            baja = '' if otra.activo else ' (dada de baja: se puede reactivar desde "Dados de baja")'
            raise ValidationError({'nombre_materia': f'Ya existe "{otra.nombre_materia}" en esa carrera '
                                                     f'y año{baja}.'})

    


class MateriaCorrelativa(models.Model):
    materia = models.ForeignKey(Materia, on_delete=models.CASCADE, related_name='materias_correlativas')
    materia_correlativa = models.ForeignKey(Materia, on_delete=models.CASCADE, related_name='correlativas_de')

    def __str__(self):
        return f"{self.materia} -> {self.materia_correlativa}"


class EstadoCursada(models.TextChoices):
    EN_CURSO = 'EN_CURSO', 'En curso'
    REGULAR = 'REGULAR', 'Cursada aprobada / Habilitado a final'
    PROMOCIONADO = 'PROMOCIONADO', 'Promocionado'
    APROBADO = 'APROBADO', 'Final aprobado'
    RECURSA = 'RECURSA', 'Recursa'
    ABANDONO = 'ABANDONO', 'Abandono'


# Estados que habilitan a cursar la correlativa siguiente.
ESTADOS_CURSADA_APROBADA = {EstadoCursada.REGULAR, EstadoCursada.PROMOCIONADO, EstadoCursada.APROBADO}
# Estados que habilitan a rendir la correlativa siguiente.
ESTADOS_FINAL_APROBADO = {EstadoCursada.PROMOCIONADO, EstadoCursada.APROBADO}
# Estados protegidos: una vez alcanzados (a mano, o PROMOCIONADO también se
# alcanza solo con nota_cursada >= 7, ver recalcular_estado) no se vuelven a
# recalcular a partir de las notas - una corrección posterior de la nota de
# cursada no los pisa.
ESTADOS_CURSADA_MANUALES = {EstadoCursada.PROMOCIONADO, EstadoCursada.ABANDONO}

# Vencimiento de la regularidad: el instituto confirmó que aplica, pero por
# ahora se deja desactivado. Al definir el plazo, se activa acá sin tocar el
# modelo ni la lógica de correlativas (fecha_regularidad ya se viene guardando).
VENCIMIENTO_REGULARIDAD_ACTIVO = False
VENCIMIENTO_REGULARIDAD_DIAS = None


class usuarios_materia(models.Model):
    materia = models.ForeignKey('Materia', on_delete=models.PROTECT, null=False, blank=False)
    usuario = models.ForeignKey('Usuario', on_delete=models.PROTECT, null=False, blank=False)  # 'Usuario' con mayúscula
    nota_cursada = models.FloatField('Nota de Cursada', null=True, blank=True)
    nota_final = models.FloatField('Nota de Final', null=True, blank=True)
    aprobada = models.BooleanField(default=False)
    condicional = models.BooleanField(default=False)
    modalidad = models.CharField('Modalidad', choices=MODALIDAD_CHOICES, max_length=20, null=True, blank=True)
    ciclo_lectivo = models.CharField('Ciclo lectivo', null=True, blank=True, max_length=100)

    # Nuevos campos agregados
    institucion = models.CharField('Institución', max_length=100, blank=True, null=True)

    estado = models.CharField('Estado', max_length=20, choices=EstadoCursada.choices, default=EstadoCursada.EN_CURSO)
    fecha_regularidad = models.DateField(
        'Fecha de regularidad', null=True, blank=True,
        help_text='Fecha en que se aprobó la cursada. Reservado para cuando se active el vencimiento de regularidad.'
    )
    ciclo_actual_desde = models.DateTimeField(
        'Inicio del ciclo de cursada actual', null=True, blank=True,
        help_text=(
            'Se renueva cada vez que el alumno vuelve a cursar después de quedar '
            'en RECURSA o ABANDONO. Los finales rendidos antes de esta fecha no '
            'cuentan para el tope de oportunidades (ver correlativas.MAX_OPORTUNIDADES_FINAL).'
        ),
    )

    TURNO_CHOICES = (
        ('Mañana','Mañana'),
        ('Tarde','Tarde'),
        ('Noche','Noche')
    )
    turno = models.CharField('Turno', max_length=20, choices=TURNO_CHOICES, blank=True, null=True)

    def __str__(self):
        return f"{self.materia} -> {self.usuario}"

    def puede_inscribirse_en_una_materia(self):
        return ((self.nota_cursada is not None and self.nota_cursada >= 4) or self.modalidad == 'Libre') and self.aprobada == False

    def puede_inscribirse_en_mesa_final(self):
        return ((self.nota_cursada is not None and self.nota_cursada >= 4) or self.modalidad == 'Libre') and self.aprobada == False

    def save(self, *args, **kwargs):
        self._detectar_nuevo_ciclo()
        self.recalcular_estado()
        super().save(*args, **kwargs)

    def _detectar_nuevo_ciclo(self):
        """
        Marca cuándo empezó el ciclo de cursada actual. Primera vez: ahora.
        Si ya existía y la fila venía de RECURSA/ABANDONO y le están cargando
        una nota_cursada distinta, es que el alumno volvió a cursar: eso
        arranca un ciclo nuevo y 'reinicia' el tope de oportunidades de
        final (los intentos de antes quedan fuera del conteo).
        """
        if not self.pk:
            self.ciclo_actual_desde = timezone.now()
            return
        anterior = type(self).objects.filter(pk=self.pk).values('estado', 'nota_cursada').first()
        if not anterior:
            return
        volvio_a_cursar = (
            anterior['estado'] in (EstadoCursada.RECURSA, EstadoCursada.ABANDONO)
            and anterior['nota_cursada'] != self.nota_cursada
        )
        if volvio_a_cursar:
            self.ciclo_actual_desde = timezone.now()

    def recalcular_estado(self):
        """
        Deriva `estado` a partir de nota_cursada/nota_final/modalidad.
        No pisa ABANDONO ni un PROMOCIONADO ya alcanzado: esos quedan
        protegidos (ver ESTADOS_CURSADA_MANUALES). Se llama sola desde
        save(), así que cualquier lugar que cargue una nota (vista, admin,
        script, test) la tiene siempre sincronizada.

        Regla de parcial/cursada confirmada con el instituto:
        - nota_cursada >= 7: promociona (aprueba toda la materia, sin
          necesidad de rendir final).
        - nota_cursada >= 4 y < 7: cursada aprobada, pero el final sigue
          siendo obligatorio (REGULAR).
        - nota_cursada < 4: desaprueba (RECURSA).
        """
        if self.estado in ESTADOS_CURSADA_MANUALES:
            return
        if self.nota_final is not None and self.nota_final >= 4:
            self.estado = EstadoCursada.APROBADO
            return
        if self.modalidad == 'Libre':
            return
        if self.nota_cursada is not None:
            if self.nota_cursada >= 7:
                self.estado = EstadoCursada.PROMOCIONADO
            elif self.nota_cursada >= 4:
                self.estado = EstadoCursada.REGULAR
                if self.fecha_regularidad is None:
                    self.fecha_regularidad = timezone.now().date()
            else:
                self.estado = EstadoCursada.RECURSA

class MesaFinal(models.Model):
    # Inscripción excepcional: si la ventana normal (inscripcionAbierta) nunca
    # se abrió o cerró antes de tiempo, Preceptor/Directivo/Secretario puede
    # igual inscribir a un alumno, siempre que falten al menos esta cantidad
    # de días para el examen.
    LIMITE_DIAS_EXCEPCION = 2

    # Toda mesa dura lo mismo (confirmado con el instituto): no hay un campo
    # de hora de fin en la base, se calcula sumando esto a `llamado`. Se usa
    # para detectar si dos mesas en la misma aula se superponen en el tiempo
    # (ver MesaFinalForm.clean en forms.py).
    DURACION = timedelta(hours=2)

    SEDE_CHOICES = (
        ('SEDE LA PLATA', 'SEDE LA PLATA'),
        ('SEDE ABASTO', 'SEDE ABASTO'),
    )

    materia = models.ForeignKey('Materia', on_delete=models.PROTECT, blank=False, null=False)
    llamado= models.DateTimeField('Llamado', null=False, blank=False)
    vigente= models.BooleanField(default=True)
    inscripcionAbierta = models.BooleanField(default=False)
    # No confundir con `vigente`: una mesa vencida sigue de alta (es historia,
    # tiene su acta). Dada de baja es una mesa anulada (ver BajaLogicaQuerySet).
    activo = campo_de_alta()

    objects = BajaLogicaQuerySet.as_manager()

    # Dónde se rinde. Aula es texto libre (no hay catálogo de aulas); sede es
    # una de las dos del instituto.
    aula = models.CharField('Aula', max_length=50, blank=True, default='')
    sede = models.CharField('Sede', max_length=20, choices=SEDE_CHOICES, blank=True, default='')

    # Datos de cierre: el preceptor los transcribe del acta en papel que
    # firmó el tribunal. Quedan vacíos hasta que se carga el primer
    # resultado de esta mesa.
    numero_acta = models.CharField('Número de acta', max_length=50, blank=True, default='')
    folio = models.CharField('Folio', max_length=50, blank=True, default='')

    def __str__(self):
        return f"{self.materia} -> {self.llamado}"

    def inscripcion_vigente(self):
        """
        Ventana real de inscripción: desde que el preceptor habilita la mesa
        (inscripcionAbierta=True) hasta el mismo día en que se rinde (llamado),
        inclusive. Después de esa fecha se considera cerrada aunque nadie la
        haya apagado a mano.
        """
        return self.inscripcionAbierta and timezone.now().date() <= self.llamado.date()

    def inscripcion_excepcional_vigente(self):
        """
        Ventana de la inscripción excepcional: no depende de inscripcionAbierta,
        pero no se puede usar si faltan menos de LIMITE_DIAS_EXCEPCION días
        para el examen.
        """
        return (self.llamado.date() - timezone.now().date()).days >= self.LIMITE_DIAS_EXCEPCION


class TribunalMesa(models.Model):
    """
    Tribunal de una mesa de final: quién preside y quiénes son vocales.

    Un mismo docente puede figurar en el tribunal de mesas distintas que
    caen en el mismo horario (mesas paralelas): a propósito no se valida
    ningún solapamiento.

    Reemplazar a alguien no borra su registro: lo marca `activo=False` y crea
    uno nuevo enlazado por `reemplaza_a`, para conservar el historial sin
    tener que tocar un acta ya generada (el acta siempre lee los activos al
    momento de imprimirse).
    """
    PRESIDENTE = 'Presidente'
    VOCAL = 'Vocal'
    ROL_CHOICES = (
        (PRESIDENTE, 'Presidente'),
        (VOCAL, 'Vocal'),
    )

    MAX_VOCALES_POR_MESA = 2

    mesa = models.ForeignKey('MesaFinal', on_delete=models.CASCADE, related_name='tribunal')
    docente = models.ForeignKey('Usuario', on_delete=models.PROTECT, related_name='tribunales')
    rol = models.CharField(max_length=20, choices=ROL_CHOICES)
    activo = models.BooleanField(default=True)
    reemplaza_a = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True, related_name='reemplazado_por'
    )
    fecha_asignacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['mesa_id', 'rol', 'fecha_asignacion']
        verbose_name = 'Tribunal de mesa'
        verbose_name_plural = 'Tribunales de mesa'

    def __str__(self):
        return f"{self.get_rol_display()}: {self.docente} ({self.mesa})"


class InscripcionFinalQuerySet(BajaLogicaQuerySet):
    def de_alta(self):
        # Cuentan las que están de alta y en una mesa de alta: dar de baja una
        # mesa no toca sus inscripciones, y si se reactiva vuelven con ella.
        return self.filter(activo=True, llamado__activo=True)

    def con_resultado(self):
        """Las que ya tienen nota, aprobado/desaprobado o ausente: son parte del acta."""
        return self.filter(Q(nota__isnull=False) | Q(aprobada__isnull=False) | Q(ausente=True))

    def sin_resultado(self):
        return self.filter(nota__isnull=True, aprobada__isnull=True, ausente=False)


class IntentoRecuperacion(models.Model):
    """Un pedido de "Recuperar contraseña", para el límite por IP (#294).

    Solo se guardan los de la ventana del límite: los más viejos se borran en
    cada pedido nuevo (ver recuperar_password).
    """
    ip = models.GenericIPAddressField()
    creado = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=['ip', 'creado'])]


class InscripcionFinal(models.Model):
    usuario = models.ForeignKey('Usuario', on_delete=models.PROTECT, blank=False, null=False)  # 'Usuario' con mayúscula
    llamado = models.ForeignKey('MesaFinal', on_delete=models.PROTECT, blank=False, null=False)
    aprobada= models.BooleanField(null=True)
    # El alumno se inscribio pero no se presento a rendir.
    ausente = models.BooleanField(default=False)
    inscripcionAbierta=models.BooleanField(default=False)

    # Resultado de ESTE llamado en particular. usuarios_materia.nota_final
    # guarda una sola nota por materia (se pisa en cada nuevo intento); este
    # campo es la fuente de verdad por intento, para no mostrarle a un
    # llamado la nota de otro (ver api_finales_inscriptos_adm).
    nota = models.FloatField('Nota', null=True, blank=True)
    # Una inscripción sin resultado se puede dar de baja (anular); con
    # resultado no, porque es parte del acta (ver bajas.py).
    activo = campo_de_alta()

    objects = InscripcionFinalQuerySet.as_manager()

    def tiene_resultado(self):
        return self.nota is not None or self.aprobada is not None or self.ausente

class Estudiante(Usuario):
    matricula= models.CharField(max_length=10,unique=True)

class Profesor(Usuario):
    especialidad = models.CharField(max_length=100)

class Directivo(Usuario):
    cargo = models.CharField(max_length=100)

class Preceptor(Usuario):
    area = models.CharField(max_length=100)


class RegistroAuditoriaInmodificable(Exception):
    """Un registro de auditoría no se cambia ni se borra una vez guardado (#271)."""


class RegistroAuditoriaQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise RegistroAuditoriaInmodificable('Los registros de auditoría no se modifican.')

    def delete(self):
        raise RegistroAuditoriaInmodificable('Los registros de auditoría no se borran.')


class RegistroAuditoria(models.Model):
    """Registro de acciones importantes: quién hizo qué, cuándo y qué cambió.

    Una vez guardado no se modifica ni se borra (#271). Lo impide el modelo y,
    en PostgreSQL, un trigger de la base (migración 0024). La única excepción
    es `usuario`, que queda en NULL si se borra la cuenta: por eso el autor se
    guarda también en autor_dni, autor_nombre y autor_rol, y no se pierde.
    """
    usuario = models.ForeignKey('Usuario', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='acciones_auditoria')
    # db_default: las columnas de la 0024 quedan con DEFAULT '' en la base, para
    # que la versión anterior de la app (que no las conoce) pueda seguir
    # registrando mientras se publica esta, o si hubiera que volver atrás.
    autor_dni = models.CharField('DNI del autor', max_length=20, blank=True, default='', db_default='')
    autor_nombre = models.CharField('Autor', max_length=255, blank=True, default='', db_default='')
    autor_rol = models.CharField('Rol del autor', max_length=20, blank=True, default='', db_default='')
    accion = models.CharField('Acción', max_length=255)
    modelo_afectado = models.CharField('Modelo', max_length=100, blank=True)
    objeto_id = models.CharField('ID del objeto', max_length=100, blank=True)
    valor_anterior = models.TextField('Valor anterior', blank=True, default='', db_default='')
    valor_nuevo = models.TextField('Valor nuevo', blank=True, default='', db_default='')
    motivo = models.TextField('Motivo', blank=True, default='', db_default='')
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    objects = RegistroAuditoriaQuerySet.as_manager()

    class Meta:
        ordering = ['-fecha']
        verbose_name = 'Registro de auditoría'
        verbose_name_plural = 'Registros de auditoría'

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RegistroAuditoriaInmodificable('Los registros de auditoría no se modifican.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroAuditoriaInmodificable('Los registros de auditoría no se borran.')

    def __str__(self):
        quien = self.autor_nombre or self.autor_dni or 'Sistema'
        return f"[{self.fecha:%Y-%m-%d %H:%M}] {quien}: {self.accion}"


# ══════════════════════════════════════════════════════════════════════════
# Inscripción automática a PRIMER AÑO (cursada en bloque).
# Al asignarle una carrera a un ESTUDIANTE, se lo inscribe en todas las
# materias de primer año de esa carrera. Escucha el M2M Usuario.carrera, así
# que cubre todos los flujos (alta individual, carga masiva, admin, etc.).
# ══════════════════════════════════════════════════════════════════════════
from django.db.models.signals import m2m_changed
from django.dispatch import receiver


@receiver(m2m_changed, sender=Usuario.carrera.through)
def inscribir_en_primer_anio(sender, instance, action, pk_set, **kwargs):
    if action != "post_add":
        return
    if not instance.es_estudiante():
        return
    for carrera_id in (pk_set or []):
        for materia in Materia.objects.de_alta().filter(carrera_id=carrera_id, anio=1):
            usuarios_materia.objects.get_or_create(usuario=instance, materia=materia)
